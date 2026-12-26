import { Code, Cpu, Database, GitBranch, Activity, Gauge } from "lucide-react";
import { Card } from "@/components/ui/card";

const specs = [
  {
    icon: Cpu,
    title: "Decision Support",
    items: [
      "Rule-based strategy signals and market-context filters",
      "Multi-timeframe price and volatility context where supported by each strategy",
      "Optional AI-assisted review as a secondary input",
      "AI output does not guarantee direction or profitability"
    ]
  },
  {
    icon: GitBranch,
    title: "Trading Engines",
    items: [
      "Scalping: hybrid_trading_bot_multiuser.py",
      "Intraday: intraday.py",
      "Structural swing: structural_swing_pro.py",
      "Available setups are controlled by the strategy catalogue and plan"
    ]
  },
  {
    icon: Activity,
    title: "MT5 Execution",
    items: [
      "MetaTrader 5 terminal integration",
      "Broker-specific symbol, tick, contract and volume specifications",
      "Order preflight checks and broker retcode handling",
      "Position, pending-order and trade-history management"
    ]
  },
  {
    icon: Database,
    title: "Platform Architecture",
    items: [
      "React and TypeScript web dashboard",
      "Supabase authentication, database and Edge Functions",
      "Python bot manager and isolated strategy processes",
      "Trade, status and account telemetry for dashboard monitoring"
    ]
  },
  {
    icon: Gauge,
    title: "Risk Guardrails",
    items: [
      "Position sizing based on broker contract economics",
      "Platform ceilings for per-trade, daily and weekly risk",
      "Minimum-lot, margin and stop-distance validation",
      "Demo-account-only gate for the forward-testing release"
    ]
  },
  {
    icon: Code,
    title: "Security & Operations",
    items: [
      "Encrypted MT5 credential storage",
      "Server-side plan and strategy entitlement checks",
      "Start/stop controls and bot audit events",
      "No withdrawal permission is requested by the trading workflow"
    ]
  }
];

export const TechnicalSpecs = () => {
  return (
    <section id="technical-specs" className="py-16 sm:py-24 md:py-32 bg-muted/30 relative overflow-hidden">
      <div className="absolute inset-0 bg-gradient-mesh opacity-20" />
      <div className="container mx-auto px-4 sm:px-6 relative z-10">
        <div className="text-center mb-12 sm:mb-16">
          <div className="inline-block px-4 py-2 rounded-full bg-gradient-surface backdrop-blur-xl border border-primary/20 mb-6">
            <span className="text-sm font-medium text-primary">PLATFORM ARCHITECTURE</span>
          </div>
          <h2 className="font-display text-3xl sm:text-4xl md:text-5xl font-bold mb-6">
            Built Around MT5 Execution and Risk Controls
          </h2>
          <p className="text-lg text-muted-foreground max-w-3xl mx-auto">
            A multi-engine trading platform with server-side entitlements, broker-aware execution checks and a demo-first release process.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {specs.map((spec) => (
            <Card key={spec.title} className="p-6 bg-card/50 backdrop-blur-sm border-border/50 hover:border-primary/50 transition-all duration-300 hover:shadow-lg hover:shadow-primary/10">
              <div className="flex items-center gap-3 mb-4">
                <div className="p-2 rounded-lg bg-primary/10">
                  <spec.icon className="w-5 h-5 text-primary" />
                </div>
                <h3 className="font-semibold text-lg">{spec.title}</h3>
              </div>
              <ul className="space-y-2">
                {spec.items.map((item) => (
                  <li key={item} className="text-sm text-muted-foreground flex items-start gap-2">
                    <span className="text-primary mt-1.5">•</span>
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>

        <div className="mt-12 p-6 bg-card/30 backdrop-blur-sm border border-border/50 rounded-lg max-w-4xl mx-auto">
          <p className="text-sm text-muted-foreground text-center">
            <span className="font-semibold text-foreground">Performance disclosure:</span> TradeBotX does not claim a verified live profitability record. Demo forward-testing data will be published only with its instrument, broker, period, sample size and execution-cost context. Trading can result in losses.
          </p>
        </div>
      </div>
    </section>
  );
};
