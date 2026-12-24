import { Shield, Eye, Lock, FileCheck, Activity, Users } from "lucide-react";
import { Card } from "@/components/ui/card";

const trustFactors = [
  {
    icon: Lock,
    title: "Protected MT5 Credentials",
    description: "MT5 passwords are encrypted before storage and decrypted only in the bot-start workflow. Never share your trading password with anyone.",
    link: "/docs#security",
  },
  {
    icon: Shield,
    title: "Risk Guardrails",
    description: "The trading engines apply platform risk ceilings and reject unsafe sizing or invalid account conditions. Risk controls reduce exposure; they cannot eliminate market risk.",
    link: "/docs#risk-management",
  },
  {
    icon: FileCheck,
    title: "Plan-Based Strategy Access",
    description: "The server checks subscription status, plan level, strategy eligibility and concurrent-bot limits before accepting a start request.",
    link: "/pricing",
  },
  {
    icon: Activity,
    title: "Demo-First Forward Testing",
    description: "The release path is controlled testing on an MT5 demo account. We do not present simulated curves or unverified returns as a live track record.",
    link: "/docs#setup-guide",
  },
  {
    icon: Eye,
    title: "User-Controlled Execution",
    description: "Choose an eligible strategy, start or stop it from your dashboard, and keep your trading funds in your own broker account.",
    link: "/docs#strategies",
  },
  {
    icon: Users,
    title: "Clear Product Scope",
    description: "The initial release targets Gold, Forex and crypto instruments supported by the connected MT5 broker. Symbol availability and contract specifications vary by broker.",
    link: "/docs#supported-markets",
  },
];

export const TrustTransparency = () => {
  return (
    <section id="trust" className="py-16 sm:py-24 md:py-32 relative overflow-hidden">
      <div className="absolute inset-0 bg-gradient-mesh opacity-20" />
      <div className="container mx-auto px-4 sm:px-6 relative z-10">
        <div className="text-center mb-12 sm:mb-16">
          <div className="inline-block px-4 py-2 rounded-full bg-gradient-surface backdrop-blur-xl border border-primary/20 mb-6">
            <span className="text-sm font-medium text-primary">RISK, CONTROL & TRANSPARENCY</span>
          </div>
          <h2 className="font-display text-3xl sm:text-4xl md:text-5xl font-bold mb-6">
            Built for Controlled Execution
          </h2>
          <p className="text-lg text-muted-foreground max-w-3xl mx-auto">
            Understand what the platform checks, what it controls and what remains your responsibility before enabling a trading strategy.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {trustFactors.map((factor) => (
            <Card
              key={factor.title}
              className="p-6 bg-card/50 backdrop-blur-sm border-border/50 hover:border-primary/50 transition-all hover:shadow-lg hover:shadow-primary/10"
            >
              <div className="w-12 h-12 rounded-lg bg-primary/10 flex items-center justify-center mb-4">
                <factor.icon className="w-6 h-6 text-primary" />
              </div>
              <h3 className="font-semibold text-lg mb-2">{factor.title}</h3>
              <p className="text-sm text-muted-foreground mb-4">{factor.description}</p>
              <a href={factor.link} className="text-sm text-primary hover:underline">
                Learn More →
              </a>
            </Card>
          ))}
        </div>
      </div>
    </section>
  );
};
