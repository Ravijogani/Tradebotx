-- Keep the plan catalogue consistent with the features exposed in the UI
-- and the entitlement checks enforced by the Edge Functions.
UPDATE public.plans
SET features = '[
  "1 Concurrent Trading Strategy",
  "Partner Brokers Only (XM, Vantage, PepperStone)",
  "Single MT5 Account Connection with Encrypted Credentials",
  "Email and Telegram Notifications",
  "AI-Powered Onboarding Assistant",
  "Basic Performance Dashboard and Trade Tracking",
  "Trade Journal and P&L Reports"
]'::jsonb,
trial_days = 0
WHERE plan_type = 'free';

UPDATE public.plans
SET features = '[
  "Up to 5 Concurrent Strategies",
  "Any Supported MT5 Broker",
  "Free and Pro Strategy Catalogue",
  "Platform Risk Guardrails and Trade Monitoring",
  "AI-Assisted Trading Insights",
  "Advanced Analytics Dashboard",
  "Detailed Trade History and Reports",
  "CSV and PDF Data Export",
  "Referral Program Access",
  "Priority Email and Telegram Alerts",
  "Priority Support Tickets"
]'::jsonb,
trial_days = 7
WHERE plan_type = 'pro';

UPDATE public.plans
SET features = '[
  "Up to 999 Concurrent Strategies",
  "Free, Pro and Enterprise Strategy Catalogue",
  "Extended Bot Monitoring and Audit Logs",
  "Advanced Analytics and Reporting",
  "Platform Risk Guardrails",
  "Enterprise-Level Strategy Access"
]'::jsonb,
trial_days = 7
WHERE plan_type = 'enterprise';
