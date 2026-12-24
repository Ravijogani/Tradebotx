import { Card } from "@/components/ui/card";
import { Activity, ShieldCheck, BarChart3, AlertTriangle } from "lucide-react";

const validationSteps = [
  {
    icon: ShieldCheck,
    title: "Demo account only",
    description: "The initial forward-testing phase is restricted to MT5 demo accounts. Real accounts are rejected by the trading engines.",
  },
  {
    icon: Activity,
    title: "Observe real execution",
    description: "Track order acceptance, fills, partial fills, spread, slippage, stop placement, latency and broker rejections.",
  },
  {
    icon: BarChart3,
    title: "Measure after costs",
    description: "Report trade count, net expectancy, drawdown, profit factor and behaviour by symbol, strategy and market regime.",
  },
  {
    icon: AlertTriangle,
    title: "Publish only verified data",
    description: "No simulated equity curves, invented win rates or guaranteed-return claims. Results will be shown only with their sample size and test period.",
  },
];

export const LivePerformance = () => {
  return (
    <section id="performance" className="py-16 sm:py-24 md:py-32 relative overflow-hidden">
      <div className="absolute inset-0 bg-gradient-to-b from-background via-primary/5 to-background" />
      <div className="container mx-auto px-4 sm:px-6 relative z-10">
        <div className="text-center mb-12 sm:mb-16">
          <div className="inline-block px-4 py-2 rounded-full bg-gradient-surface backdrop-blur-xl border border-primary/20 mb-6">
            <span className="text-sm font-medium text-primary">DEMO FORWARD TESTING</span>
          </div>
          <h2 className="font-display text-3xl sm:text-4xl md:text-5xl font-bold mb-6">
            Evidence Before Performance Claims
          </h2>
          <p className="text-lg text-muted-foreground max-w-3xl mx-auto">
            TradeBotX is being prepared for controlled live-market testing on MT5 demo accounts. We will not publish a profitability claim until actual execution data has been collected and independently reviewed for quality.
          </p>
        </div>

        <Card className="p-6 sm:p-8 bg-card/50 backdrop-blur-sm border-border/50 max-w-5xl mx-auto">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {validationSteps.map((step) => (
              <div key={step.title} className="flex gap-4">
                <div className="w-11 h-11 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                  <step.icon className="w-5 h-5 text-primary" />
                </div>
                <div>
                  <h3 className="font-semibold mb-1">{step.title}</h3>
                  <p className="text-sm text-muted-foreground">{step.description}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="mt-8 pt-6 border-t border-border/50 text-sm text-muted-foreground">
            Demo results are not the same as live-account results. Slippage, liquidity, spreads, swaps, execution rules and market conditions can differ. Trading can result in losses.
          </div>
        </Card>
      </div>
    </section>
  );
};
