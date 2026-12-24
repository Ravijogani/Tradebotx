import { serve } from "https://deno.land/std@0.190.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { handleError } from "../_shared/error-handler.ts";
import { corsHeaders } from "../_shared/cors.ts";

serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response(null, { headers: corsHeaders });
  }

  try {
    if (req.method !== "POST") {
      return new Response(JSON.stringify({ error: "Method not allowed" }), {
        status: 405,
        headers: { ...corsHeaders, "Content-Type": "application/json" },
      });
    }

    const { email: rawEmail, otpCode, otpType } = await req.json();
    const email = typeof rawEmail === "string" ? rawEmail.trim().toLowerCase() : "";
    const allowedTypes = new Set(["signup", "login", "admin_login", "forgot-password"]);

    if (!email || email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return new Response(JSON.stringify({ error: "A valid email address is required" }), {
        status: 400,
        headers: { ...corsHeaders, "Content-Type": "application/json" },
      });
    }
    if (typeof otpCode !== "string" || !/^[0-9]{6}$/.test(otpCode)
        || typeof otpType !== "string" || !allowedTypes.has(otpType)) {
      return new Response(JSON.stringify({ error: "Invalid verification request" }), {
        status: 400,
        headers: { ...corsHeaders, "Content-Type": "application/json" },
      });
    }

    const url = Deno.env.get("SUPABASE_URL");
    const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
    if (!url || !serviceKey) throw new Error("OTP verification service is not configured");

    // The service key stays inside this Edge Function. Browser clients cannot
    // call the SECURITY DEFINER verification routine or inspect OTP rows.
    const serviceClient = createClient(url, serviceKey);
    const { data, error } = await serviceClient.rpc("verify_otp_secure", {
      p_email: email,
      p_otp_code: otpCode,
      p_otp_type: otpType,
    });
    if (error) {
      console.error("OTP verification RPC failed:", error);
      throw new Error("Verification service is temporarily unavailable");
    }

    return new Response(JSON.stringify({ success: data === true }), {
      status: 200,
      headers: { ...corsHeaders, "Content-Type": "application/json" },
    });
  } catch (error) {
    return handleError(error, corsHeaders);
  }
});
