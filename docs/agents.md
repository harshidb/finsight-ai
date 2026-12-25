# Agents

Code states the facts; models say what they mean.

| Agent | Code does | Model does (standard/deep) | If it fails |
|---|---|---|---|
| Supervisor | resolves the company; all specialists always run | classifies a free-text question only when keywords do not | unknown ticker stops the run |
| Research | profile, 8-K events, news, peers, 10-K sections, revenue by segment | how the business works, each claim with a verbatim quote (only if filing text was read) | report says the business model is not established |
| Financial | XBRL metrics, trends, year-on-year changes, peer comparisons | what results mean for profitability, funding and resilience | listed as not completed |
| Market | indicators, same-date peer comparisons, data-quality checks | what past price behaviour says | as above |
| Risk | 8-K item rules, metric thresholds, macro | documented risks, each with a verbatim quote | as above |
| Strategist | every factual report section | key findings, bull and bear perspectives | facts are reported without them |
| Critic | verifies synthesis claims, one revision; warns where evidence is missing | `deep` only: second opinion on support | unchecked model text is discarded |

`quick` makes one model call and reads no filing text. `deep` reads the 10-K and 10-Q and adds
the model review.

## How a claim is verified

A model claim lists the ids of the facts it relies on. Citations are derived from those facts, and
the facts are printed under the claim. A claim is rejected if it:

- cites nothing, or cites facts that do not cover what it talks about (debt, margins, volatility...);
- states any figure (figures appear only in code-written text);
- compares companies in a way the computed comparison does not show, names a company that was not
  measured, or does not make the analysed company the subject;
- says something rose or fell when every cited change points the other way;
- uses an unsupported superlative, a forecast or advice language;
- relies only on filing or news text without quoting it word for word.

Peer comparisons use the same dates and method: price measures are recalculated over shared
trading days; fiscal-year figures are compared only if the years end within 190 days.

## What verification does not catch

These are word-and-number rules, not comprehension. A claim can pass while drawing a wrong or
empty conclusion from the right facts, mixing up cause and effect, or using wording the rules do
not recognise. Quoting proves the quote exists, not that the sentence follows from it. Read AI
text as commentary, and the facts under it as the evidence.
