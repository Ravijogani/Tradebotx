import { serve } from "https://deno.land/std@0.168.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

import { corsHeaders } from "../_shared/cors.ts";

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

    const { userStrategyId } = await req.json();

    if (!userStrategyId) {
      throw new Error('User strategy ID is required');
    }

    console.log(`Stopping trading bot for user ${user.id}, user strategy ${userStrategyId}`);

    // Get user strategy details
    const { data: userStrategy, error: userStrategyError } = await supabaseClient
      .from('user_strategies')
      .select(`
        *,
        strategies (name, python_script_path)
      `)
      .eq('id', userStrategyId)
      .eq('user_id', user.id)
      .single();

    if (userStrategyError) throw userStrategyError;

    // If already stopped, still try to clean up on remote server but don't throw error
    const alreadyStopped = !userStrategy.is_running;

    // A database flag is not proof that the MT5 worker stopped. Ask the
    // process manager first, and only commit the stopped state after it
    // confirms termination (or confirms there is no registered process).
    const botManagerUrl = Deno.env.get('LIGHTSAIL_BOT_MANAGER_URL');
    const botManagerSecret = Deno.env.get('BOT_MANAGER_SECRET');
    if (!botManagerUrl || !botManagerSecret) {
      return new Response(JSON.stringify({
        success: false,
        error: 'Bot manager is not configured; remote stop cannot be confirmed. The dashboard status was not changed.',
      }), {
        status: 503,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    let stopEndpoint: string;
    try {
      const parsedManagerUrl = new URL(botManagerUrl);
      if (
        parsedManagerUrl.protocol !== 'https:' ||
        parsedManagerUrl.username ||
        parsedManagerUrl.password ||
        parsedManagerUrl.search ||
        parsedManagerUrl.hash
      ) {
        throw new Error('Bot-manager URL must be HTTPS and must not contain embedded credentials, query strings or fragments.');
      }
      parsedManagerUrl.pathname = `${parsedManagerUrl.pathname.replace(/\\/+$/, '')}/bot/stop`;
      stopEndpoint = parsedManagerUrl.toString();
    } catch (urlError) {
      const detail = urlError instanceof Error ? urlError.message : String(urlError);
      console.error('Refusing insecure bot-manager stop transport:', detail);
      return new Response(JSON.stringify({
        success: false,
        error: 'Bot manager URL is invalid or not HTTPS. No stop secret was sent and dashboard status was not changed.',
      }), {
        status: 503,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    let remoteStopConfirmed = false;
    try {
      const stopResponse = await fetch(stopEndpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${botManagerSecret}`,
        },
        body: JSON.stringify({
          user_id: user.id,
          strategy_id: userStrategy.strategy_id,
          user_strategy_id: userStrategyId,
        }),
        signal: AbortSignal.timeout(10000),
      });

      const responseText = await stopResponse.text();
      let stopSucceeded = false;
      try {
        const parsed = JSON.parse(responseText) as { success?: boolean };
        stopSucceeded = parsed?.success === true;
      } catch { /* retain text for diagnostics */ }

      if (stopResponse.ok && stopSucceeded) {
        remoteStopConfirmed = true;
      } else if (
        stopResponse.status === 400 &&
        responseText.toLowerCase().includes('no bot running')
      ) {
        // Idempotent stop: manager has positively confirmed no process is
        // registered for this user/strategy.
        remoteStopConfirmed = true;
      } else {
        throw new Error(`Bot manager returned ${stopResponse.status}: ${responseText}`);
      }
    } catch (stopError) {
      const detail = stopError instanceof Error ? stopError.message : String(stopError);
      console.error('Remote bot stop could not be confirmed:', detail);
      return new Response(JSON.stringify({
        success: false,
        error: `Remote bot stop could not be confirmed: ${detail}. Dashboard status was not changed.`,
      }), {
        status: 503,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    if (!remoteStopConfirmed) {
      return new Response(JSON.stringify({
        success: false,
        error: 'Remote bot stop was not confirmed. Dashboard status was not changed.',
      }), {
        status: 503,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    // Only now update the database state. A failed remote request must never
    // be represented as a stopped bot in the dashboard.
    if (!alreadyStopped) {
      const { error: updateError } = await supabaseClient
        .from('user_strategies')
        .update({
          is_running: false,
          status: 'stopped',
          bot_pid: null,
          stopped_at: new Date().toISOString(),
        })
        .eq('id', userStrategyId)
        .eq('user_id', user.id);

      if (updateError) throw updateError;
      console.log(`Remote process stopped and database state updated: ${userStrategyId}`);
    } else {
      console.log(`Remote process confirmed absent for already-stopped strategy: ${userStrategyId}`);
    }

    // Get user setup and profile for notifications
    const { data: setup } = await supabaseClient
      .from('user_setup')
      .select('telegram_chat_id')
      .eq('user_id', user.id)
      .single();

    const { data: profile } = await supabaseClient
      .from('profiles')
      .select('email')
      .eq('id', user.id)
      .single();

    // Get strategy performance for email
    const { data: perfData } = await supabaseClient
      .from('strategy_performance')
      .select('total_trades, total_profit_loss')
      .eq('user_id', user.id)
      .eq('strategy_id', userStrategy.strategy_id)
      .single();

    console.log(`Strategy stopped for user ${user.id}`);

    // Log to audit trail
    const serviceClient = createClient(
      Deno.env.get('SUPABASE_URL') ?? '',
      Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? ''
    );
    
    await serviceClient.from('bot_audit_logs').insert({
      user_id: user.id,
      strategy_id: userStrategy.strategy_id,
      action: 'stop',
      performed_by: user.id,
      metadata: {
        timestamp: new Date().toISOString()
      }
    });

    // Clear heartbeat so BotStatusSync doesn't re-mark as running
    await serviceClient.from('bot_heartbeats')
      .update({ status: 'stopped', pid: null })
      .eq('user_id', user.id)
      .eq('strategy_id', userStrategy.strategy_id);

    // Send EMAIL notification for bot stop
    if (profile?.email) {
      try {
        await supabaseClient.functions.invoke('send-bot-stopped', {
          body: {
            email: profile.email,
            strategyName: userStrategy.strategies?.name || 'Unknown Strategy',
            reason: 'User requested stop',
            totalTrades: perfData?.total_trades || 0,
            totalPnL: perfData?.total_profit_loss || 0
          }
        });
        console.log(`Bot stopped email sent to ${profile.email}`);
      } catch (emailError) {
        console.error('Failed to send bot stopped email:', emailError);
      }
    }

    // Send TELEGRAM notification (if configured)
    if (setup?.telegram_chat_id && Deno.env.get('TELEGRAM_BOT_TOKEN')) {
      try {
        await supabaseClient.functions.invoke('send-telegram-notification', {
          body: {
            userId: user.id,
            type: 'strategy_status',
            title: 'Trading bot stopped',
            message: `Strategy: ${userStrategy.strategies?.name}\nTotal Trades: ${perfData?.total_trades || 0}\nTotal P&L: $${(perfData?.total_profit_loss || 0).toFixed(2)}\nStopped at: ${new Date().toLocaleString()}`,
          }
        });
      } catch (telegramError) {
        console.error('Failed to send Telegram notification:', telegramError);
      }
    }

    return new Response(
      JSON.stringify({
        success: true,
        message: alreadyStopped ? 'Trading bot was already stopped' : 'Trading bot stopped successfully',
        already_stopped: alreadyStopped,
      }),
      {
        status: 200,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );

  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    console.error('Error stopping trading bot:', error);
    return new Response(
      JSON.stringify({
        success: false,
        error: message || 'Failed to stop trading bot',
      }),
      {
        status: 400,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );
  }
});
