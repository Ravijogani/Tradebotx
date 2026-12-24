import { serve } from "https://deno.land/std@0.168.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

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

    // Get authenticated user
    const { data: { user }, error: userError } = await supabaseClient.auth.getUser();
    if (userError || !user) {
      throw new Error('Not authenticated');
    }

    const { strategyId } = await req.json();

    if (!strategyId) {
      throw new Error('Strategy ID is required');
    }

    // Enforce plan, expiry, concurrent-bot allowance and engine mapping on
    // the server before creating any "starting" state or performance records.
    const strategyAccess = await assertStrategyAccess(supabaseClient, user.id, strategyId);
    const strategyName = strategyAccess.strategyName;

    console.log(`Starting trading bot for user ${user.id}, strategy ${strategyId}, plan ${strategyAccess.planType}`);

    // Verify user setup is approved
    const { data: setup, error: setupError } = await supabaseClient
      .from('user_setup')
      .select('admin_approved, account_size, risk_per_trade, max_positions, telegram_chat_id')
      .eq('user_id', user.id)
      .single();

    if (setupError) throw setupError;
    if (!setup?.admin_approved) {
      throw new Error('Your account setup is not yet approved by admin');
    }

    // The account manager is the canonical credential vault. Never start
    // from stale MT5 fields on user_setup: they may point at a different
    // terminal than the account the customer selected in the dashboard.
    const { data: mt5Account, error: mt5AccountError } = await supabaseClient
      .from('user_mt5_accounts')
      .select('id, account_name, mt5_account, mt5_server, broker_name, account_size, is_primary, is_active')
      .eq('user_id', user.id)
      .eq('is_primary', true)
      .eq('is_active', true)
      .maybeSingle();

    if (mt5AccountError) throw mt5AccountError;
    if (!mt5Account?.id || !mt5Account.mt5_account || !mt5Account.mt5_server) {
      throw new Error('No active primary MT5 account is connected. Add and verify an account in MT5 Account Management.');
    }

    // Check actual bot status from heartbeats (source of truth)
    const { data: heartbeat } = await supabaseClient
      .from('bot_heartbeats')
      .select('*')
      .eq('user_id', user.id)
      .eq('strategy_id', strategyId)
      .maybeSingle();

    // Check if bot is actually running (fresh heartbeat within last 90 seconds)
    // Using 90 seconds to account for network delays and heartbeat intervals
    const isActuallyRunning = heartbeat && 
      new Date(heartbeat.last_heartbeat).getTime() > Date.now() - 90000 &&
      heartbeat.status === 'running';

    if (isActuallyRunning) {
      throw new Error('This strategy is already running');
    }

    // Prevent duplicate start requests for the same strategy. The plan
    // counter excludes the selected strategy, so this per-strategy guard is
    // required to stop double-clicks/retries creating duplicate processes.
    const { data: existingState, error: existingStateError } = await supabaseClient
      .from('user_strategies')
      .select('id, status, is_running, started_at')
      .eq('user_id', user.id)
      .eq('strategy_id', strategyId)
      .maybeSingle();

    if (existingStateError) throw existingStateError;
    if (existingState?.is_running || ['running', 'stopping'].includes(existingState?.status || '')) {
      throw new Error('This strategy is already running or stopping. Wait for the current state to reconcile.');
    }
    if (
      existingState?.status === 'starting' &&
      existingState.started_at &&
      new Date(existingState.started_at).getTime() > Date.now() - 120000
    ) {
      throw new Error('This strategy is already starting. Wait for the startup check before retrying.');
    }

    // Create or update user_strategy record - set status to 'starting', NOT is_running=true
    // Bot will confirm when it actually starts and gets a PID
    const { data: userStrategy, error: userStrategyError } = await supabaseClient
      .from('user_strategies')
      .upsert({
        user_id: user.id,
        strategy_id: strategyId,
        is_running: false, // Don't set to true until bot confirms it started
        status: 'starting', // Indicates bot start command was sent
        started_at: new Date().toISOString(),
        stopped_at: null,
        bot_pid: null, // Will be set by bot when it starts
      }, {
        onConflict: 'user_id,strategy_id'
      })
      .select()
      .single();

    if (userStrategyError) throw userStrategyError;

    console.log(`User strategy record created/updated: ${userStrategy.id}`);

    // Create service client for privileged operations
    const serviceClient = createClient(
      Deno.env.get('SUPABASE_URL') ?? '',
      Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? ''
    );
    
    // Check if strategy_performance record already exists (to preserve initial_balance)
    const { data: existingPerf } = await serviceClient
      .from('strategy_performance')
      .select('id, initial_balance')
      .eq('user_id', user.id)
      .eq('strategy_id', strategyId)
      .maybeSingle();

    // IMPORTANT: Only set initial_balance on FIRST bot start ever
    // On restart, preserve the original initial_balance for accurate P&L tracking
    if (!existingPerf) {
      // First time starting this strategy - create new performance record
      console.log(`First time starting strategy - setting initial balance to ${setup.account_size}`);
      await serviceClient
        .from('strategy_performance')
        .insert({
          user_id: user.id,
          strategy_id: strategyId,
          initial_balance: mt5Account.account_size || setup.account_size || 10000,
          current_balance: mt5Account.account_size || setup.account_size || 10000,
          total_trades: 0,
          winning_trades: 0,
          losing_trades: 0,
          total_profit_loss: 0,
          win_rate: 0,
          best_trade: 0,
          worst_trade: 0,
          avg_win: 0,
          avg_loss: 0,
        });
    } else {
      console.log(`Strategy performance exists - preserving initial_balance: ${existingPerf.initial_balance}`);
      // Don't reset anything - just log that we're restarting
    }

    console.log(`Strategy performance check complete for user ${user.id}`);

    // Log to audit trail
    await serviceClient.from('bot_audit_logs').insert({
      user_id: user.id,
      strategy_id: strategyId,
      action: 'start',
      performed_by: user.id,
      metadata: {
        strategy_name: strategyName,
        timestamp: new Date().toISOString()
      }
    });

    // Call trigger-bot edge function instead of direct execution
    const { data: triggerResult, error: triggerError } = await supabaseClient.functions.invoke('trigger-bot', {
      body: {
        action: 'start',
        strategyId,
        strategyName,
        mt5AccountId: mt5Account.id
      }
    });

    if (triggerError) {
      console.error('Failed to trigger bot:', triggerError);

      // The start row was created before contacting the worker. Roll it back
      // when the worker rejects/fails so the UI cannot show a permanent
      // "starting" bot that never had a process.
      await serviceClient
        .from('user_strategies')
        .update({
          is_running: false,
          status: 'stopped',
          bot_pid: null,
          stopped_at: new Date().toISOString(),
        })
        .eq('id', userStrategy.id)
        .eq('user_id', user.id);

      // Try to get the actual error message from trigger-bot response
      let errorMessage = 'Failed to start bot on remote server';
      try {
        if (triggerError.context && typeof triggerError.context.json === 'function') {
          const errorBody = await triggerError.context.json();
          if (errorBody?.error) {
            errorMessage = errorBody.error;
          }
        }
      } catch (parseError) {
        console.error('Could not parse trigger error:', parseError);
      }
      
      throw new Error(errorMessage);
    }
    
    // Also check if trigger returned success: false
    if (triggerResult && triggerResult.success === false) {
      console.error('Trigger bot returned failure:', triggerResult);
      await serviceClient
        .from('user_strategies')
        .update({
          is_running: false,
          status: 'stopped',
          bot_pid: null,
          stopped_at: new Date().toISOString(),
        })
        .eq('id', userStrategy.id)
        .eq('user_id', user.id);
      throw new Error(triggerResult.error || 'Bot manager rejected the start request');
    }

    console.log(`Bot start command sent successfully:`, triggerResult);

    // NOTE: Email notification is NOT sent here anymore
    // It will be sent by the frontend BotStatusSync component when the bot 
    // actually confirms it's running via heartbeat (to avoid false positives)
    
    // Send TELEGRAM notification immediately (if configured) - Telegram is instant feedback
    if (setup.telegram_chat_id && Deno.env.get('TELEGRAM_BOT_TOKEN')) {
      try {
        await supabaseClient.functions.invoke('send-telegram-notification', {
          body: {
            userId: user.id,
            type: 'strategy_status',
            title: 'Bot starting',
            message: `Strategy: ${strategyName}\nAccount: ${mt5Account.mt5_account}\nYou'll receive another notification when the bot is confirmed running.`,
          }
        });
      } catch (telegramError) {
        console.error('Failed to send Telegram notification:', telegramError);
      }
    }

    return new Response(
      JSON.stringify({
        success: true,
        message: 'Trading bot started successfully',
        userStrategyId: userStrategy.id,
      }),
      {
        status: 200,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );

  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    console.error('Error starting trading bot:', error);
    return new Response(
      JSON.stringify({
        success: false,
        error: message || 'Failed to start trading bot',
      }),
      {
        status: 400,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );
  }
});
