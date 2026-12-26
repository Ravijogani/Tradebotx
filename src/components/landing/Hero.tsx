import { Button } from "@/components/ui/button";
import { Link } from "react-router-dom";
import { TrendingUp, Zap, Shield, ArrowRight } from "lucide-react";
import heroImage from "@/assets/hero-trading.jpg";

export const Hero = () => {
  return (
    <section className="relative min-h-[100dvh] flex items-center justify-center overflow-hidden py-safe">
      <div className="absolute inset-0 bg-gradient-mesh opacity-50 animate-float" />
      <div
        className="absolute inset-0 z-0"
        style={{
          backgroundImage: `url(${heroImage})`,
          backgroundSize: "cover",
          backgroundPosition: "center",
        }}
      >
        <div className="absolute inset-0 bg-gradient-to-b from-background/95 via-background/85 to-background" />
      </div>

      <div className="absolute inset-0 overflow-hidden pointer-events-none">
        <div className="absolute top-1/4 left-1/4 w-64 h-64 sm:w-96 sm:h-96 bg-primary/20 rounded-full blur-3xl animate-float" />
        <div className="absolute bottom-1/4 right-1/4 w-64 h-64 sm:w-96 sm:h-96 bg-accent/20 rounded-full blur-3xl animate-float" style={{ animationDelay: "1.5s" }} />
      </div>

      <div className="container mx-auto container-padding py-8 sm:py-12 md:py-16 lg:py-20 relative z-10">
        <div className="max-w-5xl mx-auto text-center space-y-4 sm:space-y-6">
          <div className="inline-flex items-center gap-2 px-3 sm:px-4 py-2 rounded-full bg-gradient-surface backdrop-blur-xl border border-primary/20 animate-fade-in touch-target">
            <Zap className="w-4 h-4 text-primary flex-shrink-0" />
            <span className="text-xs sm:text-sm font-medium bg-gradient-to-r from-primary to-accent bg-clip-text text-transparent">
              MT5 Trading Automation
            </span>
          </div>

          <h1 className="font-display text-responsive-xl font-bold leading-[1.1] sm:leading-tight animate-fade-in-up">
            <span className="bg-gradient-to-r from-foreground via-foreground to-foreground/80 bg-clip-text text-transparent block">
              Trade with a
            </span>
            <span className="bg-gradient-to-r from-primary via-accent to-primary bg-clip-text text-transparent animate-glow-pulse block mt-1 sm:mt-2">
              Smarter System
            </span>
          </h1>

          <p className="text-responsive-base text-muted-foreground/90 max-w-3xl mx-auto leading-relaxed animate-fade-in" style={{ animationDelay: "0.2s" }}>
            Automate selected Gold, Forex and broker-supported crypto instruments through MetaTrader 5, with strategy-specific rules, account risk controls and demo-first forward testing.
          </p>

          <div className="flex flex-wrap justify-center gap-2 sm:gap-3 animate-fade-in" style={{ animationDelay: "0.3s" }}>
            <div className="flex items-center gap-2 px-3 sm:px-4 py-2 rounded-full bg-card/50 backdrop-blur-sm border border-border touch-target">
              <TrendingUp className="w-4 h-4 text-success flex-shrink-0" />
              <span className="text-xs sm:text-sm whitespace-nowrap">MT5 Integration</span>
            </div>
            <div className="flex items-center gap-2 px-3 sm:px-4 py-2 rounded-full bg-card/50 backdrop-blur-sm border border-border touch-target">
              <Shield className="w-4 h-4 text-primary flex-shrink-0" />
              <span className="text-xs sm:text-sm whitespace-nowrap">Risk Guardrails</span>
            </div>
            <div className="flex items-center gap-2 px-3 sm:px-4 py-2 rounded-full bg-card/50 backdrop-blur-sm border border-border touch-target">
              <Zap className="w-4 h-4 text-accent flex-shrink-0" />
              <span className="text-xs sm:text-sm whitespace-nowrap">Demo-First Testing</span>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row gap-3 sm:gap-4 justify-center animate-fade-in pt-2" style={{ animationDelay: "0.4s" }}>
            <Button asChild size="lg" className="text-base sm:text-lg group relative overflow-hidden bg-gradient-to-r from-primary to-accent hover:shadow-glow transition-all duration-300 w-full sm:w-auto touch-target">
              <Link to="/pricing" className="relative z-10">
                Explore Plans & Sign Up
                <ArrowRight className="ml-2 w-5 h-5 group-hover:translate-x-1 transition-transform" />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline" className="text-base sm:text-lg border-primary/30 hover:bg-primary/10 hover:border-primary/50 backdrop-blur-sm transition-all duration-300 w-full sm:w-auto touch-target">
              <Link to="/docs#setup-guide">View Setup Guide</Link>
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
};
