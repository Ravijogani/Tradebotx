import { serve } from "https://deno.land/std@0.190.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { SMTPClient } from "https://deno.land/x/denomailer@1.6.0/mod.ts";
import { getEmailTemplate, otpEmailContent } from "../_shared/email-templates.ts";
import { handleError } from "../_shared/error-handler.ts";

import { corsHeaders } from "../_shared/cors.ts";

serve(async (req) => {
  if (req.method === 'OPTIONS') {
    return new Response(null, { headers: corsHeaders });
  }

  try {
    const supabaseUrl = Deno.env.get('SUPABASE_URL')!;
    const supabaseServiceKey = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!;
    const supabase = createClient(supabaseUrl, supabaseServiceKey);

    const { email: rawEmail, otp_type, otpType = 'signup' } = await req.json();
    const email = typeof rawEmail === 'string' ? rawEmail.trim().toLowerCase() : '';
    const finalOtpType = otp_type || otpType;
    const allowedOtpTypes = new Set(['signup', 'login', 'admin_login', 'forgot-password']);

    if (!email || email.length > 254 || !/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(email)) {
      return new Response(JSON.stringify({ error: 'A valid email address is required' }), {
        status: 400,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }
    if (typeof finalOtpType !== 'string' || !allowedOtpTypes.has(finalOtpType)) {
      return new Response(JSON.stringify({ error: 'Unsupported OTP purpose' }), {
        status: 400,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    // Both rate-limit checks are mandatory. If the limiter is unavailable or
    // returns an unexpected payload, fail closed instead of silently allowing
    // unlimited OTP generation/email delivery.
    const clientIp = req.headers.get('cf-connecting-ip')
      || req.headers.get('x-real-ip')
      || req.headers.get('x-forwarded-for')?.split(',')[0]?.trim()
      || 'unknown';

    const checkLimit = async (key: string, maxRequests: number, windowSeconds: number) => {
      const { data, error } = await supabase.rpc('check_rate_limit', {
        p_key: key,
        p_max_requests: maxRequests,
        p_window_seconds: windowSeconds,
      });
      if (error || !Array.isArray(data) || data.length === 0 || typeof data[0]?.allowed !== 'boolean') {
        console.error('OTP rate limiter unavailable or returned invalid data:', error);
        throw new Error('OTP verification service is temporarily unavailable. Please try again shortly.');
      }
      return data[0].allowed as boolean;
    };

    const ipAllowed = await checkLimit(`otp:${clientIp}`, 5, 60);
    const emailAllowed = await checkLimit(`otp:email:${email}`, 3, 3600);
    if (!ipAllowed || !emailAllowed) {
      return new Response(JSON.stringify({ error: 'Too many verification requests. Please try again later.' }), {
        status: 429,
        headers: { ...corsHeaders, 'Content-Type': 'application/json' },
      });
    }

    // OTP values are generated and stored only by the database function.
    // Never accept a caller-supplied code as the code to deliver.
    const { data: otpData, error: otpError } = await supabase.rpc('generate_otp', {
      p_email: email,
      p_otp_type: finalOtpType,
    });
    if (otpError || !Array.isArray(otpData) || typeof otpData[0]?.otp_code !== 'string') {
      console.error('Error generating OTP:', otpError);
      throw new Error('Unable to generate a verification code. Please try again.');
    }
    const otpCode = otpData[0].otp_code;

    console.log('OTP generated for:', email, 'Type:', finalOtpType);
    
    // Get SMTP configuration
    const smtpHost = Deno.env.get('SMTP_HOST');
    const smtpPort = parseInt(Deno.env.get('SMTP_PORT') || '587');
    const smtpUser = Deno.env.get('SMTP_USER');
    const smtpPass = Deno.env.get('SMTP_PASS');
    const smtpFrom = Deno.env.get('SMTP_FROM') || smtpUser || 'noreply@tradebotx.com';

    if (!smtpHost || !smtpUser || !smtpPass) {
      throw new Error('SMTP configuration is missing');
    }

    const subjects = {
      'signup': 'Verify Your Email - TradeBotX',
      'login': 'Login Verification - TradeBotX',
      'admin_login': 'Admin Login Verification - TradeBotX',
      'forgot-password': 'Password Reset - TradeBotX'
    };
    
    const preheaders = {
      'signup': 'Complete your TradeBotX account setup with this verification code',
      'login': 'Your TradeBotX login verification code',
      'admin_login': 'Your TradeBotX admin login verification code',
      'forgot-password': 'Reset your TradeBotX password'
    };
    
    const subject = subjects[finalOtpType as keyof typeof subjects] || 'Verification Code - TradeBotX';
    const preheader = preheaders[finalOtpType as keyof typeof preheaders] || 'Your verification code';
    const emailBody = getEmailTemplate(
      otpEmailContent(otpCode, (finalOtpType === 'admin_login' ? 'login' : finalOtpType) as 'signup' | 'login' | 'forgot-password'),
      preheader
    );

    // Create SMTP client and send email
    const client = new SMTPClient({
      connection: {
        hostname: smtpHost,
        port: smtpPort,
        tls: true,
        auth: {
          username: smtpUser,
          password: smtpPass,
        },
      },
    });

    try {
      await client.send({
        from: smtpFrom,
        to: email,
        subject: subject,
        content: emailBody,
        html: emailBody,
      });
      
      console.log('OTP email sent successfully to:', email);
      
      await client.close();
    } catch (emailError) {
      console.error('SMTP send error:', emailError);
      throw new Error(`Failed to send email: ${emailError?.message || 'Unknown error'}`);
    }

    return new Response(
      JSON.stringify({ 
        success: true, 
        message: 'OTP sent successfully',
        expiresIn: '2 minutes'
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
