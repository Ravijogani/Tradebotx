import { serve } from "https://deno.land/std@0.190.0/http/server.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { createHmac } from "https://deno.land/std@0.177.0/node/crypto.ts";
import { handleError } from "../_shared/error-handler.ts";
import { getAuthUser, unauthorized, forbidden, timingSafeEqual } from "../_shared/auth.ts";

import { corsHeaders } from "../_shared/cors.ts";

serve(async (req) => {
  if (req.method === 'OPTIONS') {
    return new Response(null, { headers: corsHeaders });
  }

  try {
    const authUser = await getAuthUser(req);
    if (!authUser) return unauthorized(corsHeaders);

    const { razorpay_order_id, razorpay_payment_id, razorpay_signature, userId, planId } = await req.json();

    // Caller must own the subscription being upgraded — prevents cross-user replay attacks
    if (userId !== authUser.id) return forbidden(corsHeaders);

    const razorpayKeySecret = Deno.env.get('RAZORPAY_KEY_SECRET');

    if (!razorpayKeySecret) {
      throw new Error('Razorpay configuration is missing');
    }

    // Verify signature
    const text = `${razorpay_order_id}|${razorpay_payment_id}`;
    const generatedSignature = createHmac('sha256', razorpayKeySecret)
      .update(text)
      .digest('hex');

    if (!timingSafeEqual(generatedSignature, razorpay_signature)) {
      throw new Error('Invalid payment signature');
    }

    // Initialize Supabase client
    const supabaseUrl = Deno.env.get('SUPABASE_URL')!;
    const supabaseServiceKey = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!;
    const supabase = createClient(supabaseUrl, supabaseServiceKey);

    // Verify the active plan and its canonical amount from the database.
    const { data: plan, error: planError } = await supabase
      .from('plans')
      .select('price, is_active')
      .eq('id', planId)
      .single();

    if (planError || !plan || !plan.is_active) {
      throw new Error('Invalid or inactive plan ID');
    }

    const expectedAmount = Math.round(Number(plan.price) * 100);
    if (!Number.isSafeInteger(expectedAmount) || expectedAmount <= 0) {
      throw new Error('Plan amount is invalid');
    }

    // A valid checkout signature proves the callback fields were not changed,
    // but it does not independently prove the order was paid or that its
    // amount/notes belong to this user and plan. Verify both resources against
    // Razorpay's API before granting subscription access.
    const razorpayKeyId = Deno.env.get('RAZORPAY_KEY_ID');
    if (!razorpayKeyId) {
      throw new Error('Razorpay key ID is missing');
    }
    const razorpayAuth = btoa(`${razorpayKeyId}:${razorpayKeySecret}`);
    const razorpayHeaders = { 'Authorization': `Basic ${razorpayAuth}` };

    const [orderResponse, paymentResponse] = await Promise.all([
      fetch(`https://api.razorpay.com/v1/orders/${encodeURIComponent(razorpay_order_id)}`, {
        method: 'GET',
        headers: razorpayHeaders,
      }),
      fetch(`https://api.razorpay.com/v1/payments/${encodeURIComponent(razorpay_payment_id)}`, {
        method: 'GET',
        headers: razorpayHeaders,
      }),
    ]);

    if (!orderResponse.ok || !paymentResponse.ok) {
      throw new Error('Unable to verify the payment directly with Razorpay');
    }

    const [order, payment] = await Promise.all([
      orderResponse.json(),
      paymentResponse.json(),
    ]);

    if (
      order.id !== razorpay_order_id ||
      order.amount !== expectedAmount ||
      order.amount_paid !== expectedAmount ||
      order.currency !== 'INR' ||
      order.status !== 'paid' ||
      order.notes?.user_id !== userId ||
      order.notes?.plan_id !== planId
    ) {
      throw new Error('Razorpay order does not match the selected user, plan or amount');
    }

    if (
      payment.id !== razorpay_payment_id ||
      payment.order_id !== razorpay_order_id ||
      payment.amount !== expectedAmount ||
      payment.currency !== 'INR' ||
      payment.status !== 'captured' ||
      payment.captured !== true
    ) {
      throw new Error('Razorpay payment is not captured for the expected order and amount');
    }

    // The RPC records the payment and changes the user's plan in one database
    // transaction. A duplicate callback for the same verified payment is
    // idempotent and cannot extend the subscription a second time.
    const { data: applied, error: applyError } = await supabase.rpc(
      'apply_verified_razorpay_payment',
      {
        p_user_id: userId,
        p_plan_id: planId,
        p_amount: Number(plan.price),
        p_razorpay_order_id: razorpay_order_id,
        p_razorpay_payment_id: razorpay_payment_id,
      },
    );

    if (applyError) {
      console.error('Atomic subscription activation failed:', applyError);
      throw new Error('Payment is verified but subscription activation failed. Please contact support with your payment ID.');
    }

    console.log('Payment verified and subscription activation processed for user:', userId);

    return new Response(JSON.stringify({ success: true, already_processed: applied === false }), {
      status: 200,
      headers: { ...corsHeaders, 'Content-Type': 'application/json' },
    });
  } catch (error) {
    return handleError(error, corsHeaders);
  }
});
