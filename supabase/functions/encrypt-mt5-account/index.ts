import { serve } from "https://deno.land/std@0.168.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { encrypt } from "../_shared/crypto-utils.ts";
import { handleError } from "../_shared/error-handler.ts";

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

    // Verify authentication
    const { data: { user }, error: userError } = await supabaseClient.auth.getUser();
    if (userError || !user) {
      throw new Error('Not authenticated');
    }

    const { password, accountData } = await req.json();

    if (!password) {
      throw new Error('Password is required');
    }

    if (!accountData || !accountData.mt5_account || !accountData.mt5_server) {
      throw new Error('Account data is required');
    }

    // Encrypt the password
    const encryptedPassword = await encrypt(password);

    console.log(`Encrypting MT5 password for account ${accountData.mt5_account}`);

    // Only this trusted Edge Function may call the account-creation RPC:
    // browsers never receive the service-role key and cannot store plaintext
    // passwords by calling the RPC directly.
    const serviceClient = createClient(
      Deno.env.get('SUPABASE_URL') ?? '',
      Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? ''
    );

    // Create the vault record and choose its primary status in one
    // database transaction. The verified user ID is supplied by this
    // authenticated Edge Function, and account mutations share the same lock
    // as strategy starts.
    const { data, error } = await serviceClient.rpc('create_mt5_account', {
      p_user_id: user.id,
      p_account_name: accountData.account_name,
      p_mt5_account: accountData.mt5_account,
      p_mt5_password: encryptedPassword,
      p_mt5_server: accountData.mt5_server,
      p_broker_name: accountData.broker_name ?? null,
      p_account_size: Number(accountData.account_size ?? 0),
      p_is_primary: accountData.is_primary === true,
    });

    if (error) throw error;
    if (!data?.id) throw new Error('MT5 account creation did not return an account ID');

    console.log(`MT5 account encrypted and saved for user ${user.id}`);

    return new Response(
      JSON.stringify({
        success: true,
        message: 'Account saved securely',
        account_id: data.id
      }),
      {
        status: 200,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      }
    );

  } catch (error) {
    return handleError(error, corsHeaders);
  }
});