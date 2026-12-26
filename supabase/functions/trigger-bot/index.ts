import { serve } from "https://deno.land/std@0.168.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { decrypt } from "../_shared/crypto-utils.ts";

import { corsHeaders } from "../_shared/cors.ts";
import { assertStrategyAccess } from "../_shared/plan-access.ts";

serve(async (req) => {
  if (req.method === 'OPTIONS') {
    return new Response(null, { headers: corsHeaders });
  }

  try {
    const supabaseClient = createClient(
      Deno.env.get('SUPABASE_URL') ?? '',
      Deno.env.get('SUPABASE_ANON_KEY') ?? '',
      {
        global: {
          headers: { Authorization: req.headers.get('Authorization')! },
        },
      }
    );

    const { data: { user }, error: userError } = await supabaseClient.auth.getUser();
    if (userError || !user) {
      throw new Error('Not authenticated');
    }

    const { action, strategyId, mt5AccountId, reservationToken } = await req.json();

    const ALLOWED_ACTIONS = new Set(['start', 'stop']);
    if (!ALLOWED_ACTIONS.has(action)) {
      throw new Error(`Invalid action: ${action}`);
    }

    console.log(`Bot ${action} request from user ${user.id} for strategy ${strategyId}`);

    if (!strategyId) {
      throw new Error('Strategy ID is required');
    }

    // STOP is an emergency/control-plane action. It must not depend on a
    // working MT5 password, setup approval, credential decryption or strategy
    // metadata. Otherwise a user can be prevented from stopping a bot by the
    // very credential failure that should make them stop it.
    let botConfig: Record<string, string | number | null | undefined>;
    if (action === 'stop') {
      botConfig = {
        user_id: user.id,
        strategy_id: strategyId,
        action: 'stop',
      };
    } else {
      // This lower-level function can be invoked directly, so repeat the
      // server-side entitlement check here rather than trusting the caller.
      const strategyAccess = await assertStrategyAccess(supabaseClient, user.id, strategyId);
      const strategyName = strategyAccess.strategyName;
      const scriptPath = strategyAccess.scriptPath;

      // Validate setup approval separately from account credentials.
      const { data: setup, error: setupError } = await supabaseClient
        .from('user_setup')
        .select('admin_approved, risk_per_trade, max_positions, telegram_chat_id')
        .eq('user_id', user.id)
        .single();

      if (setupError) throw setupError;
      if (!setup?.admin_approved) {
        throw new Error('Account setup not approved');
      }
      if (typeof mt5AccountId !== 'string' || !mt5AccountId) {
        throw new Error('A selected MT5 account is required. Choose an active primary account and retry.');
      }

      // Revalidate the exact account chosen during startup. Ownership, active
      // status and primary status are checked server-side to prevent forged
      // IDs, stale selections and cross-user account access.
      const { data: selectedAccount, error: accountError } = await supabaseClient
        .from('user_mt5_accounts')
        .select('id, mt5_account, mt5_password, mt5_server, broker_name, account_size, is_active, is_primary')
        .eq('id', mt5AccountId)
        .eq('user_id', user.id)
        .eq('is_active', true)
        .eq('is_primary', true)
        .maybeSingle();

      if (accountError) throw accountError;
      if (!selectedAccount) {
        throw new Error('Selected MT5 account is no longer active or primary. Refresh Account Settings and retry.');
      }
      if (!selectedAccount.mt5_account || !selectedAccount.mt5_password || !selectedAccount.mt5_server) {
        throw new Error('Selected MT5 account configuration is incomplete.');
      }

      // Free-plan partner-broker access is checked against the selected vault
      // account, never a stale legacy setup value.
      if (
        strategyAccess.planType === 'free' &&
        !['XM', 'Vantage', 'PepperStone'].includes(selectedAccount.broker_name || '')
      ) {
        throw new Error('The Free plan requires an approved partner broker (XM, Vantage or PepperStone). Upgrade your plan to connect another broker.');
      }

      // No plaintext fallback: credentials must decrypt successfully.
      let decryptedPassword: string;
      try {
        decryptedPassword = await decrypt(selectedAccount.mt5_password);
      } catch (decryptError) {
        console.error('Failed to decrypt MT5 password for selected vault account');
        throw new Error('Failed to decrypt MT5 credentials. Please update the selected MT5 account password and try again.');
      }

      botConfig = {
        user_id: user.id,
        strategy_id: strategyId,
        mt5_account_id: selectedAccount.id,
        strategy_name: strategyName,
        script_path: scriptPath,
        mt5_account: selectedAccount.mt5_account,
        mt5_password: decryptedPassword,
        mt5_server: selectedAccount.mt5_server,
        account_size: selectedAccount.account_size,
        risk_per_trade: setup.risk_per_trade,
        max_positions: setup.max_positions || 3,
        telegram_chat_id: setup.telegram_chat_id,
        telegram_bot_token: Deno.env.get('TELEGRAM_BOT_TOKEN'),
        supabase_url: Deno.env.get('SUPABASE_URL'),
        supabase_service_key: Deno.env.get('SUPABASE_SERVICE_ROLE_KEY'),
        gemini_api_key: Deno.env.get('GEMINI_API_KEY'),
        action: action,
      };
    }

    // Resolve worker transport before consuming the reservation. A missing
    // URL/secret is a known pre-dispatch failure and should leave the token
    // available for a safe retry rather than marking the start uncertain.
    const LIGHTSAIL_BOT_MANAGER_URL = Deno.env.get('LIGHTSAIL_BOT_MANAGER_URL');
    const BOT_MANAGER_SECRET = Deno.env.get('BOT_MANAGER_SECRET');
    let managerEndpoint: string | null = null;
    if (LIGHTSAIL_BOT_MANAGER_URL) {
      let parsedManagerUrl: URL;
      try {
        parsedManagerUrl = new URL(LIGHTSAIL_BOT_MANAGER_URL);
      } catch {
        throw new Error('Bot-manager URL is invalid; refusing to send credentials or control secrets.');
      }
      if (
        parsedManagerUrl.protocol !== 'https:' ||
        parsedManagerUrl.username ||
        parsedManagerUrl.password ||
        parsedManagerUrl.search ||
        parsedManagerUrl.hash
      ) {
        throw new Error('Bot-manager URL must be HTTPS and must not contain embedded credentials, query strings or fragments.');
      }
      if (!BOT_MANAGER_SECRET) {
        throw new Error('Bot-manager authentication secret is not configured.');
      }
      parsedManagerUrl.pathname = `${parsedManagerUrl.pathname.replace(/\/+$/, '')}/bot/${action}`;
      managerEndpoint = parsedManagerUrl.toString();
    }
    if (action === 'start' && !managerEndpoint) {
      throw new Error('Secure bot-manager HTTPS connection is not configured. Start was not dispatched.');
    }

    // A start command must consume the one-time reservation created by
    // reserve_strategy_slot(). This blocks direct trigger-bot calls and
    // duplicate retries from launching a second worker for the same slot.
    if (action === 'start') {
      if (typeof reservationToken !== 'string' || !reservationToken) {
        throw new Error('A valid strategy start reservation is required');
      }
      const { data: reservationConsumed, error: reservationError } = await supabaseClient.rpc(
        'consume_strategy_start_reservation',
        {
          p_strategy_id: strategyId,
          p_mt5_account_id: mt5AccountId,
          p_reservation_token: reservationToken,
        }
      );
      if (reservationError || reservationConsumed !== true) {
        console.error('Strategy start reservation could not be consumed:', reservationError);
        throw new Error('Strategy start reservation is invalid, expired or already used. Start again from the dashboard.');
      }
    }

    // Send command to AWS Lightsail bot manager
    if (managerEndpoint) {
      try {
        console.log(`Attempting HTTPS to ${managerEndpoint}`);
        console.log(`Bot manager auth: ${BOT_MANAGER_SECRET ? 'configured' : 'missing'}`);
        
        // Add timeout to prevent edge function from hanging
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 8000); // 8 second timeout
        
        try {
          const response = await fetch(managerEndpoint, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${BOT_MANAGER_SECRET}`
            },
            body: JSON.stringify(botConfig),
            signal: controller.signal
          });
          
          clearTimeout(timeoutId);

          const responseText = await response.text();
          let result;
          try {
            result = JSON.parse(responseText);
          } catch {
            result = { message: responseText };
          }

          // Handle "already running" as a success case - bot is in desired state
          if (!response.ok) {
            console.error(`Bot manager HTTP error (${response.status}): ${responseText}`);
            
            // Check if this is an "already running" error - treat as success
            const isAlreadyRunning = responseText.toLowerCase().includes('already running');
            
            if (isAlreadyRunning && action === 'start') {
              console.log('Bot already running on server - syncing state');
              
              // Create service client to update database state
              const serviceClient = createClient(
                Deno.env.get('SUPABASE_URL') ?? '',
                Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? ''
              );
              
              // Update user_strategies to reflect running state
              await serviceClient
                .from('user_strategies')
                .upsert({
                  user_id: user.id,
                  strategy_id: strategyId,
                  is_running: true,
                  status: 'running',
                  started_at: new Date().toISOString(),
                  stopped_at: null,
                }, {
                  onConflict: 'user_id,strategy_id'
                });
              
              return new Response(
                JSON.stringify({
                  success: true,
                  message: 'Bot is already running - state synced',
                  method: 'http',
                  already_running: true,
                  data: result
                }),
                {
                  status: 200,
                  headers: { ...corsHeaders, 'Content-Type': 'application/json' },
                }
              );
            }
            
            throw new Error(`Bot manager returned ${response.status}: ${responseText}`);
          }

          console.log('Bot command sent via HTTP successfully:', result);
          
          return new Response(
            JSON.stringify({
              success: true,
              message: `Bot ${action} command sent successfully`,
              method: 'http',
              data: result
            }),
            {
              status: 200,
              headers: { ...corsHeaders, 'Content-Type': 'application/json' },
            }
          );
        } catch (fetchError) {
          clearTimeout(timeoutId);

          if (fetchError instanceof Error && fetchError.name === 'AbortError') {
            console.error(`Bot manager request timed out after 8 seconds`);
            throw new Error('Bot manager request timed out - server may be down');
          }
          throw fetchError;
        }
      } catch (httpError) {
        const httpMessage = httpError instanceof Error ? httpError.message : String(httpError);
        console.error(`Failed to reach bot manager via HTTP: ${httpMessage}`);
        
        // Return error immediately instead of falling back to queue silently
        // This gives user clear feedback that bot manager is unreachable
        return new Response(
          JSON.stringify({
            success: false,
            error: `Bot manager unreachable: ${httpMessage}. Please check if the trading server is running.`,
            method: 'http_failed'
          }),
          {
            status: 503,
            headers: { ...corsHeaders, 'Content-Type': 'application/json' },
          }
        );
      }
    }

    // A start command contains a decrypted password only in the direct,
    // authenticated worker request. The legacy DB queue intentionally excludes
    // credentials, so accepting a queued start would falsely report success
    // while launching without the selected vault account. Stop remains safe
    // to queue because it requires no credentials.
    if (action === 'start') {
      return new Response(
        JSON.stringify({
          success: false,
          error: 'Secure bot-manager HTTP connection is not configured. Start was not queued because MT5 credentials cannot be delivered safely through the legacy queue.',
          method: 'http_not_configured'
        }),
        {
          status: 503,
          headers: { ...corsHeaders, 'Content-Type': 'application/json' },
        }
      );
    }

    // Fallback queue is retained for credential-independent stop commands.
    console.log(`Queueing bot ${action} command in database for user ${user.id}`);
    
    const safeQueueConfig = {
      user_id: botConfig.user_id,
      strategy_id: botConfig.strategy_id,
      strategy_name: botConfig.strategy_name,
      script_path: botConfig.script_path,
      mt5_account: botConfig.mt5_account,
      mt5_server: botConfig.mt5_server,
      account_size: botConfig.account_size,
      risk_per_trade: botConfig.risk_per_trade,
      max_positions: botConfig.max_positions,
      telegram_chat_id: botConfig.telegram_chat_id,
      action: botConfig.action,
    };

    const { data: queuedCommand, error: queueError } = await supabaseClient
      .from('bot_commands')
      .insert({
        user_id: user.id,
        strategy_id: strategyId,
        action: action,
        config: safeQueueConfig,
        status: 'pending'
      })
      .select()
      .single();

    if (queueError) {
      console.error('Failed to queue command:', queueError);
      throw new Error('Failed to queue bot command. Please try again.');
    }

    return new Response(
      JSON.stringify({
        success: true,
        message: `Bot ${action} command queued successfully. It will be processed shortly.`,
        method: 'database_queue',
        command_id: queuedCommand.id
      }),
      {
        status: 200,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );

  } catch (error) {
    const message = error instanceof Error ? error.message : 'Failed to trigger bot';
    console.error('Error in trigger-bot:', error);
    return new Response(
      JSON.stringify({
        success: false,
        error: message,
      }),
      {
        status: 400,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );
  }
});
