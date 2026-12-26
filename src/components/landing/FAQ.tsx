import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";

const faqs = [
  {
    question: "What is TradeBotX?",
    answer: "TradeBotX is an MT5-connected trading automation platform. The initial release focuses on Gold, Forex and crypto instruments supported by the connected broker. It provides strategy selection, automated execution, account risk controls and trade monitoring.",
  },
  {
    question: "How does a trading bot work?",
    answer: "After signup, email verification and account setup approval, connect an MT5 account, choose a strategy available on your plan and start it from the dashboard. The scalping catalogue uses the hybrid trading engine, intraday strategies use the intraday engine, and structural swing strategies use the swing engine. Exact strategy-to-engine mappings are controlled server-side.",
  },
  {
    question: "Should I connect a live or demo MT5 account?",
    answer: "Use an MT5 demo account for the initial forward-testing phase. The current release is designed to reject real and contest accounts. Demo execution still differs from live execution, so demo results should not be treated as a promise of live performance.",
  },
  {
    question: "Which brokers are supported?",
    answer: "TradeBotX connects through MetaTrader 5. Free-plan setup is limited to the partner brokers shown during onboarding (XM, Vantage and Pepperstone). Paid plans can use other MT5 brokers where the terminal, server, symbol specifications and execution mode are compatible. Instrument availability varies by broker.",
  },
  {
    question: "What AI models do you use?",
    answer: "Some strategy workflows can use Gemini-assisted validation or analysis as a secondary input. The core strategy logic and risk controls remain code-driven. AI output is not a verified probability of success and does not guarantee a profitable trade.",
  },
  {
    question: "Can I see a verified profitability record?",
    answer: "TradeBotX is preparing for controlled demo-account forward testing. We do not currently present a verified live profitability record or guaranteed return. Once enough demo execution data exists, results should be reported with the broker, instrument, period, sample size, costs and drawdown.",
  },
  {
    question: "How are risk settings handled?",
    answer: "You can configure account and trading preferences during setup, but platform risk ceilings remain in force. The engines validate position size against broker contract economics, minimum volume, margin and stop distance. Risk controls cannot prevent all losses, gaps or execution differences.",
  },
  {
    question: "How do I get support?",
    answer: "You can use the documentation, the Telegram support channel and the published email contact. Response times and any priority support depend on the service currently offered; no 24/7 response-time guarantee is made here.",
  },
  {
    question: "What happens after a Pro or Enterprise trial ends?",
    answer: "The current signup flow creates a 7-day trial for Pro and Enterprise plans. When the trial expires, server-side entitlement checks block new strategy starts until the subscription is renewed or changed. The Free plan does not have a paid trial.",
  },
  {
    question: "Do I need trading experience?",
    answer: "You should understand the basics of trading, leverage, margin, stop-losses and the possibility of losing money before enabling automation. Start with a demo account and monitor the bot rather than assuming it can manage every market condition safely.",
  },
  {
    question: "What happens when I stop a bot?",
    answer: "Stopping a bot stops its execution process after the stop request is confirmed. Do not assume this automatically closes every open MT5 position or pending order. Check the broker terminal and manage any remaining exposure separately.",
  },
  {
    question: "Can I use multiple MT5 accounts?",
    answer: "The current bot-start workflow uses the approved MT5 account stored in the primary setup record. A separate multi-account vault component exists in the codebase but is not yet connected end-to-end to strategy execution. Multi-account execution should not be treated as available until that integration is completed and tested.",
  },
];

export const FAQ = () => {
  return (
    <section id="faq" className="py-24 bg-background">
      <div className="container mx-auto px-4 max-w-4xl">
        <div className="text-center mb-16">
          <h2 className="text-4xl md:text-5xl font-bold mb-4">
            Frequently Asked Questions
          </h2>
          <p className="text-xl text-muted-foreground">
            What to know before connecting an MT5 account
          </p>
        </div>

        <Accordion type="single" collapsible className="space-y-4">
          {faqs.map((faq, index) => (
            <AccordionItem key={index} value={`item-${index}`} className="border border-border/50 rounded-lg px-6">
              <AccordionTrigger className="text-left hover:text-primary">
                {faq.question}
              </AccordionTrigger>
              <AccordionContent className="text-muted-foreground leading-relaxed">
                {faq.answer}
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </div>
    </section>
  );
};
