<!-- Saved copy of the author's official Markdown edition, downloaded 2026-12-03 from
     https://wheelmetrics.io/blog/stock-selection-complete-guide/index.md
     Kept unedited as the reference text for fundamental stock selection (the user's source of truth). -->

---
title: "How to Select Stocks for The Wheel Strategy: The Complete Guide"
description: "The complete stock selection playbook for The Wheel Strategy: two-stage screening, four pillars of fundamentals, and the ownership test."
author: "Adrian Rosebrock"
date: 2026-11-30
lastmod: 2026-11-30
canonical: https://wheelmetrics.io/blog/stock-selection-complete-guide/
image: https://wheelmetrics.io/blog/stock-selection-complete-guide/header.jpg
categories: ["Stock Selection"]
---

> For the complete WheelMetrics content index, see [llms.txt](https://wheelmetrics.io/llms.txt). This is the Markdown edition of https://wheelmetrics.io/blog/stock-selection-complete-guide/.

# How to Select Stocks for The Wheel Strategy: The Complete Guide

By Adrian Rosebrock · Last updated November 30, 2026 · 49 min read

**Stock selection is the single biggest factor in whether The Wheel Strategy makes you money or slowly drains your account.**

Here's the short version of my consolidated stock selection playbook:

1. Only consider stocks you'd be glad to own for 6-12+ months if assigned.
2. Throw out the stocks that structurally break the Wheel (meme stocks, high-fliers, and anything you picked strictly for high premium).
3. Score the survivors on the four pillars of stock fundamentals (valuation, profitability, growth, and revisions).
4. Rank them against the entire universe with a quantitative screen.
5. Research the top names, looking for a reason to say "No."
6. Only then open the options chain.

**Essentially, you're looking at the stock first, options last.**

This guide is the complete version of that process, in the exact order I run it every week on my own account.

**Table of Contents**

- [Why Stock Selection Matters More Than Any Options Decision](https://wheelmetrics.io/blog/stock-selection-complete-guide/#why-stock-selection-matters-more-than-any-options-decision)
  - [Premium Is the Market Pricing in Risk](https://wheelmetrics.io/blog/stock-selection-complete-guide/#premium-is-the-market-pricing-in-risk)
  - [Options Can’t Rescue a Bad Stock](https://wheelmetrics.io/blog/stock-selection-complete-guide/#options-cant-rescue-a-bad-stock)
- [The Ownership Test: Would You Own It for 6-12+ Months?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-ownership-test-would-you-own-it-for-6-12-months)
  - [Why Six-Month Ownership is the Minimum](https://wheelmetrics.io/blog/stock-selection-complete-guide/#why-six-month-ownership-is-the-minimum)
  - [Selling a Put Is Committing Capital to a Business](https://wheelmetrics.io/blog/stock-selection-complete-guide/#selling-a-put-is-committing-capital-to-a-business)
  - [Conviction Comes Before the Trade](https://wheelmetrics.io/blog/stock-selection-complete-guide/#conviction-comes-before-the-trade)
  - [Assignment Becomes a Transition](https://wheelmetrics.io/blog/stock-selection-complete-guide/#assignment-becomes-a-transition)
- [The Stocks That Break the Wheel (Filter These Out First)](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-stocks-that-break-the-wheel-filter-these-out-first)
  - [Meme Stocks](https://wheelmetrics.io/blog/stock-selection-complete-guide/#meme-stocks)
  - [High-Flier Growth Stocks](https://wheelmetrics.io/blog/stock-selection-complete-guide/#high-flier-growth-stocks)
  - [Parabolic Movers](https://wheelmetrics.io/blog/stock-selection-complete-guide/#parabolic-movers)
  - [“I’ve Heard of It” Stocks](https://wheelmetrics.io/blog/stock-selection-complete-guide/#ive-heard-of-it-stocks)
  - [Stocks You Picked for the Premium](https://wheelmetrics.io/blog/stock-selection-complete-guide/#stocks-you-picked-for-the-premium)
- [Value or Growth? (The Answer Is Both)](https://wheelmetrics.io/blog/stock-selection-complete-guide/#value-or-growth-the-answer-is-both)
  - [Where Pure Value Falls Short](https://wheelmetrics.io/blog/stock-selection-complete-guide/#where-pure-value-falls-short)
  - [Where Pure Growth Breaks](https://wheelmetrics.io/blog/stock-selection-complete-guide/#where-pure-growth-breaks)
  - [The Sweet Spot](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-sweet-spot)
- [Individual Stocks or ETFs?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#individual-stocks-or-etfs)
  - [Problem #1: Capital](https://wheelmetrics.io/blog/stock-selection-complete-guide/#problem-1-capital)
  - [Problem #2: Diversification Is Why the Premium Is Thin](https://wheelmetrics.io/blog/stock-selection-complete-guide/#problem-2-diversification-is-why-the-premium-is-thin)
  - [The Stock vs. ETFs Tradeoff](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-stock-vs-etfs-tradeoff)
- [Can You Afford to Wheel It?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#can-you-afford-to-wheel-it)
  - [The 20% Rule](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-20-rule)
  - [The Small-Account Problem](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-small-account-problem)
- [The Four Pillars of Stock Fundamentals](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-four-pillars-of-stock-fundamentals)
- [Pillar 1: Valuation (Is the Price Right?)](https://wheelmetrics.io/blog/stock-selection-complete-guide/#pillar-1-valuation-is-the-price-right)
  - [Question 1: Is It Cheap Relative to Its Own History?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-1-is-it-cheap-relative-to-its-own-history)
  - [Question 2: Am I Paying a Fair Price for the Growth?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-2-am-i-paying-a-fair-price-for-the-growth)
  - [Question 3: Is It Cheap Relative to Its Peers?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-3-is-it-cheap-relative-to-its-peers)
  - [Question 4: Am I Paid to Own This Stock?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-4-am-i-paid-to-own-this-stock)
  - [Price Tells You the Cost, Quality Tells You What You’re Buying](https://wheelmetrics.io/blog/stock-selection-complete-guide/#price-tells-you-the-cost-quality-tells-you-what-youre-buying)
- [Pillar 2: Profitability (Is It a Good Business?)](https://wheelmetrics.io/blog/stock-selection-complete-guide/#pillar-2-profitability-is-it-a-good-business)
  - [Question 1: Does It Earn a High Return on the Capital It Uses?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-1-does-it-earn-a-high-return-on-the-capital-it-uses)
  - [Question 2: How Much of Each Sale Does It Actually Keep?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-2-how-much-of-each-sale-does-it-actually-keep)
  - [Question 3: Are the Profits Real, or Just on Paper?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-3-are-the-profits-real-or-just-on-paper)
  - [Look At the Pattern](https://wheelmetrics.io/blog/stock-selection-complete-guide/#look-at-the-pattern)
- [Pillar 3: Growth (Is the Business Getting Bigger?)](https://wheelmetrics.io/blog/stock-selection-complete-guide/#pillar-3-growth-is-the-business-getting-bigger)
  - [Question 1: Is the Business Actually Getting Bigger?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-1-is-the-business-actually-getting-bigger)
  - [Question 2: Is That Growth Reaching the Bottom Line?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-2-is-that-growth-reaching-the-bottom-line)
  - [Question 3: Is the Growth Expected to Continue?](https://wheelmetrics.io/blog/stock-selection-complete-guide/#question-3-is-the-growth-expected-to-continue)
  - [Two Cautions on Forward Numbers](https://wheelmetrics.io/blog/stock-selection-complete-guide/#two-cautions-on-forward-numbers)
- [Pillar 4: Revisions and Forward Guidance (Where Is It Headed?)](https://wheelmetrics.io/blog/stock-selection-complete-guide/#pillar-4-revisions-and-forward-guidance-where-is-it-headed)
  - [Beating Earnings Is a Low Bar](https://wheelmetrics.io/blog/stock-selection-complete-guide/#beating-earnings-is-a-low-bar)
  - [Forward Signal #1: Which Way Analysts Are Moving](https://wheelmetrics.io/blog/stock-selection-complete-guide/#forward-signal-1-which-way-analysts-are-moving)
  - [Forward Signal #2: What Management Is Telling You](https://wheelmetrics.io/blog/stock-selection-complete-guide/#forward-signal-2-what-management-is-telling-you)
  - [Why a Company Can Beat and Still Fall](https://wheelmetrics.io/blog/stock-selection-complete-guide/#why-a-company-can-beat-and-still-fall)
  - [Why This Matters for the Wheel](https://wheelmetrics.io/blog/stock-selection-complete-guide/#why-this-matters-for-the-wheel)
- [Reading the Four Fundamental Pillars Together](https://wheelmetrics.io/blog/stock-selection-complete-guide/#reading-the-four-fundamental-pillars-together)
  - [A Simple Decision Rule](https://wheelmetrics.io/blog/stock-selection-complete-guide/#a-simple-decision-rule)
  - [Why Alignment Matters So Much on the Wheel](https://wheelmetrics.io/blog/stock-selection-complete-guide/#why-alignment-matters-so-much-on-the-wheel)
- [From Thousands of Stocks to a Handful: The Two-Stage Screening Process](https://wheelmetrics.io/blog/stock-selection-complete-guide/#from-thousands-of-stocks-to-a-handful-the-two-stage-screening-process)
  - [Quantamental: Combining Fundamentals with Quantitative Analysis](https://wheelmetrics.io/blog/stock-selection-complete-guide/#quantamental-combining-fundamentals-with-quantitative-analysis)
  - [Stage 1: The Stock Pre-Screener](https://wheelmetrics.io/blog/stock-selection-complete-guide/#stage-1-the-stock-pre-screener)
  - [Stage 2: The Options Screener](https://wheelmetrics.io/blog/stock-selection-complete-guide/#stage-2-the-options-screener)
  - [Stocks First, Options Second](https://wheelmetrics.io/blog/stock-selection-complete-guide/#stocks-first-options-second)
- [Research the Shortlist: Go Hunting for the Reason to Say No](https://wheelmetrics.io/blog/stock-selection-complete-guide/#research-the-shortlist-go-hunting-for-the-reason-to-say-no)
  - [Step 1: Explain the Business in One Sentence](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-1-explain-the-business-in-one-sentence)
  - [Step 2: Read the Last Earnings Report and the Balance Sheet](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-2-read-the-last-earnings-report-and-the-balance-sheet)
  - [Step 3: Check the Direction of Revisions](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-3-check-the-direction-of-revisions)
  - [Step 4: Read the Chart for Your Strike, Not for a Signal](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-4-read-the-chart-for-your-strike-not-for-a-signal)
  - [Step 5: Hunt for the Red Flags](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-5-hunt-for-the-red-flags)
  - [Step 6: Write the One-Paragraph Thesis](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-6-write-the-one-paragraph-thesis)
- [Putting It All Together: An Example Trade](https://wheelmetrics.io/blog/stock-selection-complete-guide/#putting-it-all-together-an-example-trade)
  - [Step 1: The Ownership Test](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-1-the-ownership-test)
  - [Step 2: The Four Pillars](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-2-the-four-pillars)
  - [Step 3: Ranking](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-3-ranking)
  - [Step 4: The Chart](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-4-the-chart)
  - [Step 5: The Red Flags](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-5-the-red-flags)
  - [Step 6: The Thesis](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-6-the-thesis)
  - [Step 7: The Options](https://wheelmetrics.io/blog/stock-selection-complete-guide/#step-7-the-options)
  - [The Payoff: Assignment Was Boring](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-payoff-assignment-was-boring)
  - [Judgment Cuts Both Ways](https://wheelmetrics.io/blog/stock-selection-complete-guide/#judgment-cuts-both-ways)
- [Stock Selection Mistakes That Cost Wheel Traders the Most](https://wheelmetrics.io/blog/stock-selection-complete-guide/#stock-selection-mistakes-that-cost-wheel-traders-the-most)
- [Stock Selection Quick Reference](https://wheelmetrics.io/blog/stock-selection-complete-guide/#stock-selection-quick-reference)
- [Your Stock Selection Learning Path](https://wheelmetrics.io/blog/stock-selection-complete-guide/#your-stock-selection-learning-path)
- [The Stock, Not the Option, Is the Trade](https://wheelmetrics.io/blog/stock-selection-complete-guide/#the-stock-not-the-option-is-the-trade)

## Why Stock Selection Matters More Than Any Options Decision

![Bare concrete frame of a building under construction, representing the foundation every Wheel trade is built on](https://wheelmetrics.io/blog/stock-selection-complete-guide/concrete-building-frame.jpg)

This is how most traders (incorrectly) pick a stock to run The Wheel Strategy on:

1. Open an options screener and sort by premium.
2. Spot a ticker they've vaguely heard of.
3. Sell a put because the yield looks incredible.
4. Get assigned.
5. Watch the stock keep falling.

The option you sell lasts 30 to 45 days. Maybe 7 to 14 if you're trading weeklies.

**But if you get assigned, the stock can stay with you for _months_.**

You hold it through earnings reports, market pullbacks, sector rotations, and whatever the macro environment throws at you next. 

**The option contract expires. The stock doesn't. So if you're picking a stock to Wheel, you need to be _intentional_ in your stock selection.**

Stock selection comes first, options chain second.

### Premium Is the Market Pricing in Risk

There's a second reason the stock has to come first.

**The fattest premiums in the market almost always sit on the worst businesses.**

That's not a coincidence. Option premium is driven by implied volatility, and implied volatility is the market's estimate of how violently a stock might move. When a put pays an eye-watering yield, the market is telling you it expects a big move, and it's charging accordingly.

Sort by premium first, and you'll walk straight into the names you should be avoiding.

_(I've watched a lot of people learn this one the expensive way.)_

### Options Can't Rescue a Bad Stock

The other mistake is assuming you can manage your way out of a poor stock pick.

Sometimes you can, but often you can't.

Rolling down and out doesn't help when a stock is repricing 40% lower and has no fundamental reason to come back. Selling covered calls above your cost basis stops paying well when the stock is in freefall.

When the stock is good, the options are easy to manage. When the stock is bad, every options decision you make afterward is damage control.

**Get the stock right and the options take care of themselves. Get it wrong and no amount of rolling will save you.**

The rest of this guide is my full stock selection system, including:

- The ownership test
- The stocks to filter out 
- The four pillars of stock fundamentals 
- My two-stage screening process
- My stock research process

Let's dive in.

## The Ownership Test: Would You Own It for 6-12+ Months?

![Long straight road through a tunnel of trees, representing the 6-12+ month commitment of owning a Wheel stock](https://wheelmetrics.io/blog/stock-selection-complete-guide/tree-lined-long-road.jpg)

Every Wheel trade I make has to pass one question before I look at a single option:

> _Would I be glad to own 100 shares of this stock for 6 to 12 months, at the price I'd get assigned?_

Notice the word "glad." I didn't use the words "tolerate" or "survive."

**If your honest answer is anything but a _"Yes"_, the stock has no business in your Wheel portfolio.**

The rest of this guide will help you evaluate whether a stock is a _"Yes"_ or a _"No"_.

### Why Six-Month Ownership is the Minimum

Six months isn't an arbitrary number.

When a cash secured put gets assigned, you move into the covered call phase, and that phase can take a while. If the stock dropped well below your strike, you're selling calls above your cost basis and waiting for the price to recover, collecting premium as you go.

That process (cost basis grinding) works, but it isn't fast. A full Wheel cycle with assignment can easily take six months, and longer if the stock fell hard.

So the question isn't whether you'd like the stock for the next 30 days...it's whether you'd still like it after a bad quarter, a market selloff, and four months of selling covered calls.

### Selling a Put Is Committing Capital to a Business

When you sell a cash secured put, it's easy to think of the trade as "collecting premium."

That's half of it.

**The other half is a standing offer to buy 100 shares of a business at the strike price.**

If the stock drops below your strike, that offer gets filled. You now own the business, at exactly the price you agreed to. So the **decision deserves the same rigor you'd use if you were buying those 100 shares outright**, because if things go against you, that's what happens.

### Conviction Comes Before the Trade

The trap goes like this.

You see a fat premium on your screener. You glance at the company. _"Sure, this seems fine."_ You click sell.

In this mindset, you're rationalizing a decision you've already decided on because you wanted the high premium.

**Conviction is the opposite order. You decide you'd be glad to own the business first, _then_ you go looking for a good way to get paid while you wait to buy it.**

An alternate way to conceptualize The Wheel Strategy is to think of it as getting paid to wait while a limit order fills. This mindset helps you think of it less as "selling premium" and more along the lines of _"I'm getting paid while I wait to be assigned on a company I want to own anyway."_

This conviction test eliminates most of what blows up Wheel accounts, including meme stocks, speculative biotech, and whatever is trending on Reddit that week.

### Assignment Becomes a Transition

When you've done this work, the most common fear in the Wheel (_"What if I get assigned?"_) mostly disappears.

**Assignment on a stock you wanted to own is just the strategy working as designed.**

You move from the cash secured put phase to the covered call phase, grind your cost basis lower, and wait for the stock to be called away. 

I cover the mechanics of that transition in [what happens when your cash secured put gets assigned](https://wheelmetrics.io/blog/cash-secured-put-assignment/) and [how to sell covered calls after assignment](https://wheelmetrics.io/blog/sell-covered-calls-after-assignment/).

For the full ownership test, including what conviction feels like versus what desperation feels like after assignment, read [Choose Stocks You Want to Own Long-Term for The Wheel Strategy](https://wheelmetrics.io/blog/choose-stocks-to-own-wheel-strategy/).

## The Stocks That Break the Wheel (Filter These Out First)

![Close-up of a red stop light, representing the stocks to filter out before you screen anything](https://wheelmetrics.io/blog/stock-selection-complete-guide/red-stop-light.jpg)

Before you screen, there are a number of categories of stocks I'd throw out _immediately_ before you tempt yourself with the premium, including meme stocks, high-flier growth stocks, and parabolic movers.

The reason comes down to the Wheel's payoff structure:

- **Cash secured puts** give you full exposure to the downside, minus the small premium you collected.
- **Covered calls** cap your upside at the strike, no matter how far the stock runs.

**So the Wheel loses on both ends with stocks that make huge moves.**

A stock that _might double_ or _might halve_ is the worst possible shape for a strategy that caps your gains and keeps your losses. The following categories of stocks tend to have these behaviors.

### Meme Stocks

A meme stock is a stock whose price is driven mainly by social media hype and crowd sentiment, rather than by the underlying business.

The premiums on these names are enormous, which is what makes them so tempting. But when you get assigned and the stock gaps down 40-60%, there's no fundamental floor underneath it to catch the falling price, because the "thesis" was the crowd, and the crowd moved on.

I use the following test to help filter out meme stocks:

> _Can you explain why this stock should be worth more in 12 months based on earnings growth and business fundamentals alone? Does this business move more in line with fundamentals or crowd sentiment?_

_**Note:** Volatile doesn't automatically mean meme. If the volatility has a fundamental explanation (an industry cycle, a commodity price), it's not meme-driven. If the volatility_ is _the stock's identity, it is._

I provided a case study on SoFi in [Why You Should Avoid Meme Stocks for The Wheel Strategy](https://wheelmetrics.io/blog/avoid-meme-stocks-wheel-strategy/) which shows how to avoid meme stock traps.

### High-Flier Growth Stocks

**High-flier growth stocks are real businesses with real revenue, but are trading at valuations that _price in years of perfect execution._**

They look like great Wheel candidates, because the premiums are huge and the companies are household names. But the Wheel works against you on both sides.

On the put side, a 40-60% correction may blow straight through your strike, leaving you assigned on a stock trading well below your cost basis. 

On the call side, if the stock rips 30% in a month, your covered call caps your upside at the strike.

**If you want to own a high-growth stock, just buy the stock. Don't try to Wheel it.**

I walk through a case study using Tesla in [Why You Should Avoid High-Flier Growth Stocks for The Wheel Strategy](https://wheelmetrics.io/blog/avoid-high-growth-stocks-wheel-strategy/).

### Parabolic Movers

A stock that's gone vertical (up several hundred to a thousand percent in a year) can have excellent fundamentals but still be a _terrible_ Wheel candidate.

The problem is the chart. There's no support level underneath a parabolic move, which means there's no price where you can confidently say "I'd be glad to be assigned here."

### "I've Heard of It" Stocks

You use their product. You see their ads. Your friends own the stock.

But none of that is fundamental analysis.

**Knowing a brand and knowing a business are two completely different things.**

Familiarity creates a false sense of safety. Don't Wheel a stock unless you understand the business.

### Stocks You Picked for the Premium

If the premium is the main reason you're looking at a stock, you've inverted the process.

You found an attractive option, then worked backward to justify owning the company.

**The premium should be one of the _last_ things you evaluate, not the first.**

Here's the litmus test that catches every category above:

> _Would you buy this stock outright and hold it if options didn't exist?_

**If the answer is no, don't sell a put on it.**

## Value or Growth? (The Answer Is Both)

![Sailboat with a full sail on calm water, representing value's stability and growth's tailwind working together](https://wheelmetrics.io/blog/stock-selection-complete-guide/sailboat-tailwind.jpg)

Once you've filtered out the obvious landmines, you'll run into one of the loudest arguments in options communities: should you Wheel value stocks or growth stocks?

The answer is both.

### Where Pure Value Falls Short

Value stocks feel safe. They're cheap, they're stable, and many pay a dividend.

But pure value has three problems on the Wheel.

1. **Thin premiums:** Low volatility means low implied volatility, which means you're collecting small premiums for the capital you're tying up.
2. **The sideways grind:** A stock that goes nowhere for a year gives you nothing between cycles except the premium.
3. **The value trap:** A stock can be cheap because the business is breaking, and every drop makes it look _cheaper_ (i.e., the trap of "averaging down").

That last one is the most dangerous.

A stock falls 10%, and the valuation screen says it's an even better deal. It falls another 10%, and it's a better deal still. So you get assigned, sell covered calls, maybe sell another put lower, and you're averaging into a business that's repricing itself downward one "bargain" at a time.

### Where Pure Growth Breaks

Pure growth fails the way I described in the high-flier section. The premiums are great, but the valuation leaves no margin of safety, and the Wheel's payoff structure punishes the big moves.

### The Sweet Spot

**What you _actually want_ is a stock with value characteristics underneath it and growth characteristics behind it. Value keeps you safe if you're assigned. Growth pays you while you wait.**

1. The value side (reasonable valuation, real profits, a clean balance sheet) means that if you get assigned, you own a business that can hold its value through a rough stretch.
2. The growth side means the stock tends to drift higher between Wheel cycles, and it keeps enough volatility in the stock to pay you a premium worth collecting. You're grinding premium on a stock that's getting more valuable while you hold it.

**That's why I don't think of "value vs. growth" as a choice at all. I measure both, using the four pillars of stock fundamentals later in this guide.**

For a side-by-side comparison of a stock in the sweet spot against a perfectly decent value stock that just grinds without any volatility or premium, read [Value Stocks vs. Growth Stocks for The Wheel Strategy](https://wheelmetrics.io/blog/value-vs-growth-stocks-wheel-strategy/).

## Individual Stocks or ETFs?

![Wicker basket of mixed fruit and vegetables, representing an ETF's diversified basket of holdings](https://wheelmetrics.io/blog/stock-selection-complete-guide/mixed-produce-basket.jpg)

**If stock selection is this much work, why not skip it and Wheel an ETF?**

You can, actually. SPY, QQQ, and IWM are all optionable, deeply liquid, and the mechanics are identical.

But Wheeling the popular ETFs has two problems.

### Problem #1: Capital

At the time of this writing, SPY trades north of $700. One cash secured put on it ties up more than $70,000.

That's more than the entire portfolio value for the majority of traders cutting their teeth on The Wheel. 

Conversely, plenty of _quality individual stocks_ are far more accessible, with a single contract tying up $3,000-$20,000.

### Problem #2: Diversification Is Why the Premium Is Thin

An ETF holds hundreds of stocks. That diversification helps reduce variance, and therefore helps protect against big movers in either direction. That's what makes it safer.

_It's also what makes the premium small._

**Diversification keeps an index's volatility low, low volatility means low implied volatility, and low implied volatility means you collect less premium for the same capital. The safety you're buying _is_ the premium you're giving up.**

You can learn more in my [stocks vs. ETFs breakdown](https://wheelmetrics.io/blog/stocks-vs-etfs-wheel-strategy/).

### The Stock vs. ETFs Tradeoff

**Wheeling ETFs isn't wrong, just be aware that you're swapping premium for protection against single-stock blowups.**

If you don't have the time or inclination to research individual businesses, that swap can be perfectly reasonable. 

ETFs can also make sense for a sector view. If you like energy for the next year but don't want to bet on one specific company, Wheeling a sector fund lets you trade the view and leaves the basket to pick the winners.

Regardless, using ETFs is a fine default, but it's not a massive edge.

The edge in the Wheel comes from selecting individual stocks that pay a meaningful premium _and_ that you'd be glad to own.

## Can You Afford to Wheel It?

![Hands opening a wallet to check what's inside, representing whether your account can afford the stock](https://wheelmetrics.io/blog/stock-selection-complete-guide/hands-opening-wallet.jpg)

Recall that one cash secured put secures 100 shares, so the capital you tie up is the strike price times 100.

A $30 strike ties up $3,000. A $300 strike ties up $30,000.

That sounds obvious, but it changes which stocks are candidates _for your account_.

Here's what one contract cost on a few names from the same week's board, measured against a modest $35,000 account:

| Ticker | Last price | Approx. capital to secure one put | vs. a $35,000 account |
|--------|-----------|-----------------------------------|-----------------------|
| `MU` | $893.40 | $89,340 | Can't secure a single contract |
| `AVGO` | $325.58 | $32,558 | About 93% of the account in one position |
| `ESTC` | $102.55 | $10,255 | About 29% of the account in one position |
| `OSCR` | $31.52 | $3,152 | About 9% of the account |

_**Note:** Prices as of October 26, 2026._

### The 20% Rule

I use the following per-position sizing rule, originally covered in my [Wheel Strategy guide](https://wheelmetrics.io/blog/wheel-strategy-guide/):

- **5% of the account:** Low conviction or uncertain conditions.
- **10-15% of the account:** The standard default for most positions.
- **15-20% of the account:** High conviction only.

> _**Never exceed 20% of total capital in a single position, regardless of how certain you feel.**_

The danger becomes concentration risk. If you end up allocating 50%+ of your portfolio to a _single position_, and that position blows up, you risk tanking your entire account.

For example, let's run the table above through those rules.

`MU` and `AVGO` are excellent businesses, but neither is a Wheel candidate for a $35K account. `MU` can't be secured at all, and `AVGO` technically fits but would put 93% of the account into a single position &mdash; essentially betting your _entire_ portfolio on one company.

`ESTC` would put 29% of the account into one position, well over the cap. `OSCR` lands at about 9%, just under the standard 10-15% band and comfortably inside the 20% cap.

### The Small-Account Problem

All that said, when you're running a smaller account (sub-$50K), you're _likely_ going to bend (and even break) the 20% max position rule.

There just aren't that many _truly_ high-quality businesses at lower share prices. When your account is $15,000-$30,000, the number of stocks that are both excellent _and_ affordable at 10-15% per position gets small fast.

That's one of the real downsides of running a small Wheel account. True diversification across 5+ positions inside the 5-20% bands doesn't become practical until you're closer to $100,000 (see [How Much Capital Do You Need for The Wheel Strategy?](https://wheelmetrics.io/blog/wheel-strategy-capital-requirements/) for more details).

**What I suggest doing on a small Wheel account:**

- Prioritize quality stocks at lower share prices, and accept that the list is shorter.
- If one position has to run above 20%, size everything else around it and keep more dry powder.
- Treat an account around $15,000 as a learning account, and focus on executing the process well rather than on the dollar results.

As you gain more confidence (and grow your portfolio size), you'll be able to apply the 20% max position diversification rule.

## The Four Pillars of Stock Fundamentals

![Four white columns holding up a roof against the sky, representing the four pillars behind a Wheel-worthy stock](https://wheelmetrics.io/blog/stock-selection-complete-guide/four-white-columns.jpg)

Once a stock survives the ownership test and the affordability check, you need evidence.

**The _"I'd be glad to own it"_ has to be backed by something more than a vibe or a gut feeling.**

That evidence comes from my four pillars of stock fundamentals:

| Pillar | Question | Key metrics | Deep dive |
|--------|--------------|-------------|-----------|
| **Valuation** | Is the price right? | P/E vs. history and peers, PEG, EV/EBITDA, P/FCF, dividend yield | [Valuation Metrics](https://wheelmetrics.io/blog/valuation-metrics-wheel-strategy/) |
| **Profitability** | Is it a good business? | ROIC, net profit margin, FCF-to-net-income | [Profitability Metrics](https://wheelmetrics.io/blog/profitability-metrics-wheel-strategy/) |
| **Growth** | Is it getting bigger? | 5-year revenue growth, 5-year EPS growth, forward revenue growth | [Growth Metrics](https://wheelmetrics.io/blog/growth-metrics-wheel-strategy/) |
| **Revisions** | Where is it headed? | Analyst estimate revisions, management guidance | [Revisions and Forward Guidance](https://wheelmetrics.io/blog/revisions-forward-guidance-wheel-strategy/) |

There's an important asymmetry in that table.

Valuation, profitability, and growth are all _backward-looking_. They tell you what the business has already done. Revisions is the only pillar that is _forward-looking_.

You need both.

You need to be able to look in the rear-view mirror to confirm where you have been, while simultaneously keeping an eye out the windshield, looking for potholes.

## Pillar 1: Valuation (Is the Price Right?)

![Labeled bins of coffee beans beside a scale, representing weighing a stock's price against its history and peers](https://wheelmetrics.io/blog/stock-selection-complete-guide/coffee-bean-bins-scale.jpg)

**A great business bought at the wrong price is still a bad trade.**

If you're assigned on a quality company you overpaid for, you still bought high. Any disappointment (an earnings miss, a guidance cut, a sector rotation) and you're underwater with no cushion.

Valuation is your margin of safety on the Wheel. It's the buffer between "the stock dipped" and "I'm stuck."

I evaluate valuation with four questions.

### Question 1: Is It Cheap Relative to Its Own History?

Every stock has a "normal" valuation multiple that it tends to trade around over time.

When a stock trades below its own normal multiple, the gap between today's price and where it would trade at a normal multiple is potential upside. The depressed price gives you a floor to be assigned into.

**But a discount only means something if the business hasn't broken.**

A stock trading at half its historical multiple because its industry is collapsing is being repriced, and the low multiple is the market telling you so.

### Question 2: Am I Paying a Fair Price for the Growth?

A P/E ratio on its own can't tell you whether a stock is expensive, because it ignores how fast earnings are growing.

That's what the PEG ratio fixes. PEG divides the P/E by the expected earnings growth rate:

- A PEG _below_ 1 means you're getting the growth at a discount.
- A PEG _around_ 1 means you're paying roughly fair value for the growth.
- A PEG _well_ above 1 means the growth has to actually deliver for the price to make sense.

This is [Growth at a Reasonable Price (GARP)](https://www.investopedia.com/terms/g/garp.asp), and for the Wheel it's an excellent metric to look at.

### Question 3: Is It Cheap Relative to Its Peers?

The third lens compares a stock against its sector, using three multiples:

- **P/E** compares price to earnings (the most common starting point).
- **EV/EBITDA** compares the whole company (including its debt) to its operating earnings, so it shows you how much leverage is baked into the price.
- **P/FCF** compares price to free cash flow, the real cash that lets a company survive the months you might be holding it after assignment.

**Every one of these numbers is meaningless until you compare it to the stock's sector.**

A P/E of 25 is cheap for a fast-growing software company and expensive for a slow-growing utility. Always compare against the sector median, never against an abstract "good" number.

The strongest valuation signal is when both lenses agree: the stock is cheap relative to its own history _and_ cheap relative to its peers.

### Question 4: Am I Paid to Own This Stock?

Finally, I look at the dividend.

A dividend is _not_ a requirement. In fact, many of my favorite Wheel stocks don't pay one.

**But when you get assigned and move into the covered call phase, a dividend is a second income stream stacked on top of your premium while you wait for the stock to recover or get called away.**

### Price Tells You the Cost, Quality Tells You What You're Buying

That's why valuation is only the first pillar. A cheap stock attached to a weak business is just a cheap way to lose money (which brings us to profitability).

For the full walkthrough with real examples, including how to estimate upside to a normal multiple, read [Valuation Metrics for Wheel Strategy Stock Screening](https://wheelmetrics.io/blog/valuation-metrics-wheel-strategy/).

## Pillar 2: Profitability (Is It a Good Business?)

![Vintage cash register with a dollars-and-cents display, representing how much of each sale a business keeps](https://wheelmetrics.io/blog/stock-selection-complete-guide/vintage-cash-register.jpg)

**Profitable companies recover from drawdowns. Unprofitable ones sometimes don't.**

And on the Wheel, you're the one left holding the stock after assignment.

So the question is: can the business you might own for six months generate real returns on its own?

I check profitability with three questions.

### Question 1: Does It Earn a High Return on the Capital It Uses?

Return on invested capital (ROIC) answers the following question:

> _For every dollar the business has put to work (debt and equity combined), how many cents of profit does it earn back each year?_

**ROIC is the single most important profitability number, because it tells you whether the business creates value or destroys it.**

The S&P 500's long-run average annual return is [roughly 10%](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histretSP.html), so the widely used quality bar is ROIC of about 15% or higher. A business that can't comfortably out-earn the index on its own capital isn't one you should be excited to own.

_**Note:** I prefer ROIC over return on equity (ROE). ROE ignores debt, so a company can inflate it just by borrowing. ROIC puts debt in the denominator, so leverage can't fake it._

### Question 2: How Much of Each Sale Does It Actually Keep?

**Net profit margin tells you how many cents of every dollar of revenue survive as profit after every expense.**

As a rule of thumb, look for double-digit net margins (about 10% or more).

But margins need context more than any other metric. Some business models run structurally thin margins: distributors, contract manufacturers, and insurers all fall in this bucket. A thin margin on one of those businesses can be completely normal.

So when a margin looks low, ask _why_ before you judge it.

### Question 3: Are the Profits Real, or Just on Paper?

Net income is an accounting figure. Free cash flow is the actual cash left over after the business pays to run and maintain itself.

FCF-to-net-income tells you how much of reported profit shows up as real cash:

- Around 80-100% or higher means the profits are real.
- Well below that means you need to perform a deeper dive into the business (heavy capital spending during an expansion is a good one; aggressive accounting is a bad one).

### Look At the Pattern

A stock that's strong on two profitability measures with one explainable miss can still be a great Wheel candidate, _as long as you understand the miss._ A stock that's weak on all three is telling you to move along.

You'll see an "explainable miss" in action in the Oscar Health walkthrough later: an elite ROIC, exceptional cash conversion, and a thin net margin that makes sense for its industry.

> _**A cheap stock with weak profitability is a value trap, not a bargain.**_

To see these three metrics compared across five real stocks, read [Profitability Metrics for Wheel Strategy Stock Screening](https://wheelmetrics.io/blog/profitability-metrics-wheel-strategy/).

## Pillar 3: Growth (Is the Business Getting Bigger?)

![Young plant with several sets of leaves growing from the soil, representing a steady, believable growth trajectory](https://wheelmetrics.io/blog/stock-selection-complete-guide/young-plant-growing.jpg)

Earlier in this guide I told you to avoid high-flier growth stocks.

Now I'm going to tell you growth is non-negotiable.

Both are true.

**You want a strong, _believable_ growth trajectory.**

Why does growth matter specifically for the Wheel? Because in a stagnant business, you're collecting thin premium on dead capital. Growth is what lifts the stock between cycles, so your cost basis grinding happens on a stock that's getting more valuable.

I check growth with three questions.

### Question 1: Is the Business Actually Getting Bigger?

**I like to look at average annual revenue growth over the past five years.**

The widely used floor is about 5%. Below that, the business is roughly treading water, especially after inflation.

Modest growth is also fine. A company growing revenue 6% a year with strong profitability is a perfectly good Wheel candidate. You don't need a flashy number. What you need is to clear the bar.

### Question 2: Is That Growth Reaching the Bottom Line?

Now compare five-year earnings per share (EPS) growth to revenue growth. The floor I use for EPS is about 7% a year.

I also look at the relationship between the two:

- **EPS growing faster than revenue:** Margins are expanding, so each dollar of sales is becoming more profitable (find out _why_, and whether it repeats).
- **Revenue growing faster than EPS:** The business is getting bigger without getting more profitable per share, often because of dilution, acquisitions, or shrinking margins.

> _Revenue growth without EPS growth just means the company is running a bigger business at the same or worse economics._

### Question 3: Is the Growth Expected to Continue?

The first two questions look backward.

The third looks forward: what is the analyst consensus for next year's revenue growth? Again, roughly 7% or better is a reasonable floor.

**What's important here is the _trajectory_.**

Compare the forward number to the five-year number:

- **Accelerating:** Forward growth is above the trailing rate, which is a tailwind.
- **Steady:** Forward growth is in line with history.
- **Decelerating:** Forward growth is falling below the trailing rate (the history looks fine, but the story may be fading).

For young companies without five years of history, lean harder on the forward numbers and on profitability.

### Two Cautions on Forward Numbers

Before you trust a forward growth estimate, check two things.

First, cyclical upswings inflate forward numbers. A memory chip maker or an energy company can post _huge_ forward growth at the top of its cycle, but that number tells you about the cycle itself, _not_ the business.

Second, a profitless story stock can post the same forward number as a profitable compounder, with none of the substance behind it. Growth only counts when the other pillars back it up.

For more details on growth metrics, see [Growth Metrics for Wheel Strategy Stock Screening](https://wheelmetrics.io/blog/growth-metrics-wheel-strategy/).

## Pillar 4: Revisions and Forward Guidance (Where Is It Headed?)

![View of the road ahead through a car windshield, with the rearview mirror above, representing forward-looking signals over past results](https://wheelmetrics.io/blog/stock-selection-complete-guide/windshield-road-ahead.jpg)

Here's a scenario that confuses a lot of traders.

A company announces its earnings and revenue, beating both...

_...yet the stock falls the next morning?_

How?

**Because the market prices the future, not the past.**

**Beating both EPS and revenue may not be enough. Investors are also looking at forward guidance from management.**

An earnings report tells you what a business did during a quarter that's already over. By the time you read it, it's history. The market is trading what happens _next_.

### Beating Earnings Is a Low Bar

Over the last five years, roughly 78% of S&P 500 companies beat their EPS estimate in a typical quarter, [according to FactSet](https://insight.factset.com/). 

**In modern markets, a beat is the _expected_ outcome.**

You can pull up a company that beat eight quarters in a row, and not one of those green checkmarks tells you what next quarter looks like.

So I look at two forward signals instead.

### Forward Signal #1: Which Way Analysts Are Moving

The analysts who cover a company publish estimates for its future revenue and earnings. When they raise those estimates, that's an upward revision. When they cut them, that's a downward revision.

**The signal here is the _direction_ and the _breadth_ of the revisions, not the rating itself.**

Analyst ratings and price targets are herd-driven, backward-looking, and sometimes conflicted. But when 20 analysts raise their EPS estimates and none cut them, the people who model this business full time are collectively getting more optimistic. That tells you something.

### Forward Signal #2: What Management Is Telling You

Guidance is management's own forecast for upcoming quarters.

It's the freshest, most authoritative read on the future, because it comes from the people who see the orders, the costs, and the demand before anyone outside the building does.

When management raises guidance, they're telling you business is getting better. When they cut it, they're telling you it's getting worse, often before the numbers show it.

### Why a Company Can Beat and Still Fall

If you put the two signals together and the confusing scenario above tends to make sense:

- **Beat the quarter, raised guidance:** The strongest setup, with the past and the future both confirming.
- **Beat the quarter, cut guidance:** The "beat and fall," where the beat was already priced in and the lowered future was not.
- **Missed the quarter, cut guidance:** The worst case, with the past and the future both rolling over.

### Why This Matters for the Wheel

Rising estimates can help establish a floor under the kind of stock you want to be assigned on.

Falling estimates are the early warning that a "cheap" stock is cheap for a reason. A stock down 20% with estimates being cut is a falling knife while a stock down 20% with estimates holding or rising might be a gift.

This is also the pillar most retail traders skip entirely, because it's the hardest to track by hand. The proprietary system behind [WheelMetrics Pro](https://wheelmetrics.io/pro/) incorporates revisions and forward guidance into its scoring, so the forward signal is already baked in before you ever look at a chart.

To learn more, I'd suggest reading the following article: [Revisions and Forward Guidance Metrics for Wheel Strategy Stock Screening](https://wheelmetrics.io/blog/revisions-forward-guidance-wheel-strategy/).

## Reading the Four Fundamental Pillars Together

![Close-up of the meshing gears in a watch movement, representing the four pillars working together](https://wheelmetrics.io/blog/stock-selection-complete-guide/watch-movement-gears.jpg)

So far we've looked at each of the fundamental pillars individually. But looking at them in isolation can be a trap:

- A stock that's cheap but shrinking is a value trap.
- A stock that's growing but wildly overvalued is a correction waiting to happen.
- A stock that's highly profitable but seeing estimates cut may be peaking.

**Each pillar can look great on its own. Only the full picture tells you the truth.**

Compare a genuine Wheel candidate and a value trap across the four pillars:

| Pillar | Wheel candidate | Value trap |
|--------|-----------------|------------|
| **Valuation** | Fair or better | Very cheap |
| **Profitability** | Strong returns on capital, real cash flow | Thin returns, cash flow slipping |
| **Growth** | Revenue and earnings growing | Flat or shrinking |
| **Revisions** | Estimates steady or rising | Analysts cutting their numbers |

A single valuation screen would have flagged the value trap as the better buy. This is why we look at them all together.

### A Simple Decision Rule

When I read the four pillars on a stock, I sort it into one of three buckets:

- **All four aligned:** A strong candidate.
- **Strong on three, with one miss you can explain:** Still a candidate, as long as you genuinely understand the miss.
- **Weak on two or more, or one miss you can't explain:** Pass.

That middle bucket is where judgment lives. A thin margin on an insurer, low cash conversion during a capital-heavy expansion, or slowing growth on a stock that's already cheap can all be explainable. "I don't know why the margins collapsed" isn't.

### Why Alignment Matters So Much on the Wheel

The strike you sell a put at is a standing offer to own the business.

When all four pillars agree, assignment hands you a stock that's fairly priced, genuinely profitable, still growing, and with Wall Street's estimates moving the right way.

**That's a stock you're glad to hold.**

## From Thousands of Stocks to a Handful: The Two-Stage Screening Process

![Tunnel of thousands of stacked books narrowing to a point, representing a screen that narrows thousands of stocks to a handful](https://wheelmetrics.io/blog/stock-selection-complete-guide/book-tunnel-funnel.jpg)

Performing a proper four-pillar analysis on a stock could take _hours_...and there are _thousands_ of optionable stocks on the market.

You can do this type of analysis on five names, but you can't do it on five hundred.

That's where quantitative analysis comes in.

### Quantamental: Combining Fundamentals with Quantitative Analysis

Fundamental analysis asks: _"Is this a good business, and is the price right?"_ 

Quantitative analysis asks: _"How does this stock rank against everything else?"_ 

That blend of the two is often called **quantamental**, and it's the engine behind how I screen stocks for the Wheel.

### Stage 1: The Stock Pre-Screener

The first stage runs on fundamentals and quality only.

Its job is to answer one question for every stock in the universe:

> _Is this a business I'd want to own, at a reasonable price?_

It scores each stock on the four pillars, ranks the universe, and filters out everything that doesn't clear the bar. A few thousand optionable stocks go in. A few dozen quality names come out.

**Options don't enter the picture at all in stage one. We're _only_ focusing on stock quality.**

### Stage 2: The Options Screener

Only the stocks that survived stage one get passed to the options screener.

Now you're looking at [strike, delta, DTE, and premium](https://wheelmetrics.io/blog/screen-filter-cash-secured-puts/), hunting for the best cash secured put (or, after assignment, the best [covered call](https://wheelmetrics.io/blog/screen-filter-covered-calls/)) setup this week. The few dozen quality names become a handful of actual trades.

### Stocks First, Options Second

Most traders run this process backwards.

They open an options screener, sort by premium or annualized yield, and find a fat number staring back at them. Then they look at the stock and talk themselves into it.

When the stock pre-screener runs first, that mistake becomes structurally impossible.

**You can't chase premium on a junk stock if the junk stock never shows up on your screen.**

It got filtered out in stage one, so it never reaches stage two. The quality screen doesn't just help you make good decisions; it removes the bad ones from view.

To see how fundamental and quantitative analysis each work on their own, and why I moved away from pure quant swing trading, read [Combining Fundamental and Quantitative Analysis for The Wheel Strategy](https://wheelmetrics.io/blog/fundamental-quantitative-analysis-wheel-strategy/).

## Research the Shortlist: Go Hunting for the Reason to Say No

![Hand ticking off a handwritten checklist, representing the step-by-step research process](https://wheelmetrics.io/blog/stock-selection-complete-guide/handwritten-checklist.jpg)

At this point you should have a list of ranked stocks that you're considering selling a put on. But you're not done yet.

The screen can tell you a stock is cheap, profitable, growing, and seeing upward revisions. It can't tell you whether _you_ should own it.

So when a stock makes the shortlist, the temptation is to go find a few more reasons to agree with the screen.

_Don't._

**The job of research is to go hunting for the reason to say "No."** If the stock survives an honest attempt to kill it, you don't have a hunch anymore. You have a thesis.

This is the six-step process I run on every name before it earns a strike.

### Step 1: Explain the Business in One Sentence

Can you explain how this company makes money in a single sentence?

Pin down what the company sells, who buys it, and what would have to break for that to stop. Then understand its sector well enough to know what "normal" risk looks like there (commodity prices for a miner, interest rates for a REIT, medical costs for an insurer).

### Step 2: Read the Last Earnings Report and the Balance Sheet

Read the most recent quarter for three things:

1. Revenue and earnings versus expectations.
2. Whether guidance was raised, held, or cut.
3. What management said about demand, margins, and headwinds.

**The direction of guidance usually matters more than the headline beat.**

Then check the balance sheet: debt, cash, and whether free cash flow tracks net income. A clean balance sheet is what lets a company (and you) hold through a drawdown instead of getting forced out at the worst moment. The company's investor-relations page has the earnings release, while the full 10-Q or 10-K can be found on [SEC EDGAR](https://www.sec.gov/edgar/search/).

### Step 3: Check the Direction of Revisions

Are analysts raising or cutting their estimates over the last few months?

This is the forward-looking cross-check on everything you just read in the earnings report. When the fundamentals and the revisions agree, a candidate becomes a conviction name.

### Step 4: Read the Chart for Your Strike, Not for a Signal

Look at where the stock has found buyers before, the range it's been trading in, and what price would be a genuine bargain versus merely fair. 

A strike at or below a real support level is a price you can defend owning at.

### Step 5: Hunt for the Red Flags

My checklist of things a stock screener can't easily see:

- **Customer or revenue concentration:** One client or one product is most of the business.
- **Geopolitical or ownership risk:** Heavy foreign exposure, or an ownership structure that can change the story overnight.
- **Litigation or a regulatory overhang:** Something that could reprice the whole company.
- **Management or governance problems:** A CEO who just announced their exit, or a board you don't trust.
- **A binary catalyst inside your put's window:** Earnings, an FDA decision, or a court ruling landing before your cash secured put expires.
- **Accounting tells:** Net income with no free cash flow behind it, or a story the filings don't support.

_**Note:** The binary-catalyst check is a put-side decision. When you sell a cash secured put, you're deciding whether to take on the stock at all, so you can choose not to straddle an earnings report. Once you're assigned and selling covered calls, you already own the shares and carry the earnings risk regardless. Selling the call doesn't add to it._

Any one of these can be a hard no on a stock that scores beautifully.

**The cost of passing on a stock is zero.**

### Step 6: Write the One-Paragraph Thesis

If you can't write down why you'd own the stock for the next 6-12 months in a few plain sentences, you have a hunch, and you don't sell puts on hunches.

A usable thesis has three parts:

1. **Why own it:** Why the business is worth owning.
2. **Why now:** What the setup currently is.
3. **What would change my mind:** The invalidation.

Writing down what would break the thesis _before_ you're in the trade is how you avoid rationalizing your way through a loss while the stock falls.

For the full six-step process with real examples, see [How to Research a Stock Before Running The Wheel Strategy](https://wheelmetrics.io/blog/research-stock-before-wheel-strategy/).

## Putting It All Together: An Example Trade

![Bar chart of OSCR put gamma exposure by strike, before and after the October 23 expiration](https://wheelmetrics.io/blog/stock-selection-complete-guide/oscr-put-walls.png)

*OSCR put walls before vs. after expiration, October 21, 2026 (3 DTE, $33.57 spot)*

Let's put the entire process together using one of my own trades.

On October 23, 2026, I was assigned 100 shares of `OSCR` (Oscar Health). Here's how each step in this guide applied to that trade.

### Step 1: The Ownership Test

Would I be glad to own 100 shares of Oscar Health for the next 6-12 months?

Let's work through the rules:

- **Not a meme stock:** The case for owning it is the business, not the crowd.
- **Not a high-flier:** It trades at a discount to a normal earnings multiple, not a nosebleed one.
- **Not parabolic:** It's traded in a range of roughly $28-$34 since early July.
- **Affordable:** One contract ties up about $3,200, roughly 12% of a $27,000 account, right inside the standard 10-15% band.

### Step 2: The Four Pillars

Here's how Oscar Health's four pillars read when I sold the put:

| Pillar | What the numbers show for `OSCR` |
|--------|----------------------------------|
| **Valuation** | About 131% implied upside to a normal earnings multiple |
| **Profitability** | ROIC around 31%, free cash flow roughly 8x net income (795%), net cash on the balance sheet, but a thin 3.6% net margin |
| **Growth** | About 57% annual revenue growth over five years, with roughly 11% expected next year |
| **Revisions** | 8 EPS estimates revised up, 0 down; 6 revenue estimates up, 3 down (last 3 months). 2026 consensus EPS ($1.94) up about 75% over 3 months |

Using these metrics we can evaluate each of the four fundamental pillars:

- **Valuation:** More than 100% upside to a normal multiple.
- **Profitability:** A 31% ROIC is well above the 15% bar. Free cash flow is about eight times reported net income, which is extraordinary cash conversion. Additionally, the company has more cash than debt.
- **Growth:** Revenue has compounded fast over five years, and the forward estimate of about 11% is still above the 7% floor. 
- **Revisions:** Eight analysts raised their EPS estimates and none cut them. Revenue revisions are more mixed (6 up, 3 down), but the EPS picture is clear, and the 2026 EPS consensus has climbed about 75% in three months.

#### Sanity Checking Myself

There's one number in that table that didn't clear my threshold: a 3.6% net margin.

That's well below the 10% rule of thumb, and it bothered me a bit. In my own notes that week, I wrote that the profit margin is "a bit low for my liking," but the free cash flow to net income is fantastic.

**This is the "one miss you can explain" bucket from earlier.**

Health insurers pay most of the premium they collect back out as medical claims, so thin net margins are a feature of the business model rather than a sign that something's broken. Combined with an elite ROIC and cash conversion that dwarfs reported earnings, the margin is a question I can answer, not a reason to pass.

### Step 3: Ranking

`OSCR` ranked near the top of the quantamental stock screener for the week of October 26. The quantitative screen agreed with the fundamental read: this was one of the strongest names in the universe that week, and it cleared stage one easily.

### Step 4: The Chart

Since early July 2026, Oscar Health had been trading in a range of roughly $28 to $34.

A $32 strike sits inside a range the stock has spent months in, not at the top of a spike. If I'm assigned at $32, I'm buying the stock at a price it has repeatedly traded at, with the bottom of the range a few dollars below.

The chart above adds one more layer I use on short-dated trades: where the heavy put positioning sits. Before the October 23 expiration, there were large put walls at $33.50, $33, and $32 (at or above my strike). After expiration, the biggest wall by far was at $30, holding more than 35% of total put gamma.

### Step 5: The Red Flags

I went looking for the reason to say no.

The margin was the main thing that gave me pause, and I've already explained why I'm comfortable with it.

Earnings were coming up in early November. But the binary-catalyst check is a put-side decision, and the put I sold expired on October 23, well before the report. Once I was assigned, I owned the shares and the earnings risk came with them, whether I sold a covered call or not.

### Step 6: The Thesis

Here's the one-paragraph thesis, in three parts:

> **Why I own it:** It's a quality company across every pillar. More than 100% upside to a normal earnings multiple, an "Excellent" value rating and a "Strong" growth rating, free cash flow to net income that's extremely good, more cash than debt, revenue growth above 10% expected next year, and analysts raising their EPS estimates with nobody cutting.

> **Why now:** The stock has been range-bound between roughly $28 and $34 since early July, so I can sell a put inside a range it's held for months. And implied volatility is elevated well above historical volatility, which means the put pays well, and if I'm assigned, the covered calls pay well too.

> **What would change my mind:** A close below the bottom of the $28 range, EPS revisions turning negative, or a guidance cut on the November earnings call.

### Step 7: The Options

Only now did I open the options chain.

Here's the trade, and what happened next:

| Step | Detail |
|------|--------|
| **CSP opened** | 10/21/2026, $32 strike, 10/23 expiry (2 DTE), $0.17 premium ($17) |
| **Setup** | Spot $33.45 (4.3% out of the money), 75% IV vs. 44% / 50% / 68% HV (1M / 3M / 12M), delta under 0.20 |
| **ROC if expired** | 0.53% over 2 days ($17 / $3,200) |
| **Capital secured** | $3,200 |
| **Outcome** | Assigned 10/23/2026; cost basis $31.83 ($32 − $0.17) |
| **Next phase** | 10/26/2026: sold the $31.50 covered call, 11/06 expiry (11 DTE), $1.79 premium ($179) |

_**Note:** These are real trades from my public WheelMetrics account._

A few things to notice about the options side:

- **Implied volatility was rich against reality:** 75% IV against [historical volatility](https://wheelmetrics.io/blog/what-is-historical-volatility/) of 44-68% means I was selling volatility that was expensive relative to how much the stock had actually moved (more on that in [What Is Implied Volatility?](https://wheelmetrics.io/blog/what-is-implied-volatility/)). This implies I was being compensated fairly for the risk I was taking on, which is _exactly_ what we want when selling options.
- **The [delta](https://wheelmetrics.io/blog/understanding-delta-wheel-strategy/) was under 0.20:** A modest probability of assignment, with the strike 4.3% below the current price.
- **The strike was a price I'd chosen in advance:** Inside the range, at a put wall, with a thesis behind it.

### The Payoff: Assignment Was Boring

On October 23, Oscar Health closed below $32, and I was assigned.

**And it was boring.**

I owned 100 shares at a $31.83 cost basis, of a company I had already decided I'd be glad to own at that price. There was nothing to panic about, because nothing about the thesis had changed. The stock had simply drifted lower inside its range.

So I moved to the next phase of the Wheel.

Three days later I sold the $31.50 covered call for $179. The same elevated implied volatility that made the put worth selling made the covered call worth selling too, exactly as the "why now" part of the thesis said it would.

_**Note:** This position is still open as I write this, so I can't tell you how it ends. That's fine. The point of this example is the process: every decision before the options chain made assignment a planned step instead of a problem._

### Judgment Cuts Both Ways

Sometimes judgment takes conviction away, like when a red flag rules out a stock that scores beautifully.

Sometimes it _adds_ conviction the numbers don't justify on their own. In [Combining Fundamental and Quantitative Analysis](https://wheelmetrics.io/blog/fundamental-quantitative-analysis-wheel-strategy/), I walk through a REIT whose numbers say "expensive and thin returns," and whose tenant (the U.S. Postal Service) says "about as safe as rent collection gets."

**Conviction comes from the read, not the rank.**

## Stock Selection Mistakes That Cost Wheel Traders the Most

![Yellow pencil snapped in two on weathered wood, representing common stock selection mistakes](https://wheelmetrics.io/blog/stock-selection-complete-guide/broken-pencil.jpg)

I hear from a lot of Wheel traders, and the same stock selection mistakes come up again and again.

One reader put it about as honestly as it gets:

> _I was on a good run until I wasn't. Got stuck with COIN, PLTR, etc. I got emotional. Broke my own rules. And lost all my gains._

_(For what it's worth, I've made more than a few of these myself.)_

These are the ten mistakes I see most often, including my recommended fix:

1. **Picking the stock for the premium:** Run my two-stage screening process, stock quality first and options second.
2. **Mistaking brand recognition for a thesis:** Write the one-paragraph thesis. Doing so will force you to evaluate company quality.
3. **Wheeling meme stocks or leveraged ETFs:** If the price is driven by the crowd or by daily leverage, it fails the ownership test.
4. **Chasing a parabolic chart:** No support means no strike you'd be glad to be assigned at.
5. **Averaging down into a value trap:** Check the forward signals before you open a position.
6. **Ignoring revisions and guidance entirely:** Make sure you're not just looking in the rear-view mirror, also look out the windshield so you know where you are going.
7. **Selling a put with earnings inside the window:** Check the earnings date before you sell, and decide _deliberately_ whether you want that risk.
8. **Letting the screen concentrate you in one sector:** When one industry dominates the top of the board, ask whether it's quality or a cycle (typically it's a cycle).
9. **Wheeling a stock you can't size:** Keep each position under 20% of the account wherever you possibly can to mitigate concentration risk.
10. **No written invalidation:** Decide what would change your mind before the trade, so you exit by rule instead of by emotion.
Every one of these mistakes is made upstream, before the option is sold. That's good news, because it means every one of them is avoidable (or mitigatable).

## Stock Selection Quick Reference

Here's my complete stock selection playbook. Bookmark it and come back to it as a reference.

| Step / Topic | Key Insight | Common Mistake | Deep Dive |
|--------------|-------------|----------------|-----------|
| **Ownership Test** | Only Wheel stocks you'd be glad to own for 6-12+ months at your strike | Selling a put on a stock you'd never buy outright | [Choose Stocks to Own](https://wheelmetrics.io/blog/choose-stocks-to-own-wheel-strategy/) |
| **Meme Stocks** | Fat premium on a crowd-driven stock is compensation for danger | Treating a popular ticker as a thesis | [Avoid Meme Stocks](https://wheelmetrics.io/blog/avoid-meme-stocks-wheel-strategy/) |
| **High-Flier Growth** | The Wheel caps your upside while still exposing you to downside | Wheeling a stock you should just buy and hold | [Avoid High-Flier Growth Stocks](https://wheelmetrics.io/blog/avoid-high-growth-stocks-wheel-strategy/) |
| **Value vs. Growth** | Value keeps you safe if assigned, growth pays you while you wait | Picking value vs. growth instead of measuring both | [Value vs. Growth](https://wheelmetrics.io/blog/value-vs-growth-stocks-wheel-strategy/) |
| **Stocks vs. ETFs** | An ETF's safety is the premium you give up | Expecting edge from a default "easy" choice | [Stocks vs. ETFs](https://wheelmetrics.io/blog/stocks-vs-etfs-wheel-strategy/) |
| **Valuation** | A great business at the wrong price is still a bad trade | Judging a multiple without comparing to history and sector | [Valuation Metrics](https://wheelmetrics.io/blog/valuation-metrics-wheel-strategy/) |
| **Profitability** | ROIC is the single most important quality number | Buying a cheap stock with weak profitability | [Profitability Metrics](https://wheelmetrics.io/blog/profitability-metrics-wheel-strategy/) |
| **Growth** | You want a believable trajectory, not the biggest number | Trusting a forward number inflated by a cycle | [Growth Metrics](https://wheelmetrics.io/blog/growth-metrics-wheel-strategy/) |
| **Revisions and Guidance** | Backward confirms, forward decides | Reading an earnings beat as a forward signal | [Revisions and Forward Guidance](https://wheelmetrics.io/blog/revisions-forward-guidance-wheel-strategy/) |
| **Two-Stage Screening** | Pre-screen the stock, then screen the options | Sorting by premium first | [Fundamental + Quantitative Analysis](https://wheelmetrics.io/blog/fundamental-quantitative-analysis-wheel-strategy/) |
| **Research and Thesis** | Hunt for the reason to say no, then write down the invalidation | Researching only to confirm what the screen said | [Research a Stock](https://wheelmetrics.io/blog/research-stock-before-wheel-strategy/) |

And here are my rules of thumb for the four stock fundamental pillars:

| Metric | Starting bar |
|--------|--------------|
| **ROIC** | 15% or higher |
| **Net profit margin** | 10% or higher |
| **Free cash flow to net income** | 80-100% or higher |
| **5-year revenue growth** | 5% a year or higher |
| **5-year EPS growth** | 7% a year or higher |
| **Forward revenue growth** | 7% or higher |
| **Forward PEG** | Below 1 means growth at a discount |

_**Note:** These are starting bars, not laws. A stock can miss one and still be a great candidate if you can explain the miss. Read the pattern across all four pillars._

## Your Stock Selection Learning Path

![Stone steps leading up a forest trail, representing a step-by-step learning path](https://wheelmetrics.io/blog/stock-selection-complete-guide/learning-path.jpg)

I designed this sequence deliberately to help you understand how to identify high-quality stocks to Wheel. I suggest reading these guides in order.

1. [Choose Stocks You Want to Own Long-Term](https://wheelmetrics.io/blog/choose-stocks-to-own-wheel-strategy/): The 6-12+ month ownership test and the four pillars that back it up.
2. [Why You Should Avoid Meme Stocks](https://wheelmetrics.io/blog/avoid-meme-stocks-wheel-strategy/): Includes case studies on meme stocks that blew up.
3. [Why You Should Avoid High-Flier Growth Stocks](https://wheelmetrics.io/blog/avoid-high-growth-stocks-wheel-strategy/): Why capped upside can break growth stocks.
4. [Value Stocks vs. Growth Stocks](https://wheelmetrics.io/blog/value-vs-growth-stocks-wheel-strategy/): Finding the sweet spot between value and growth stocks.
5. [Should You Use Stocks or ETFs?](https://wheelmetrics.io/blog/stocks-vs-etfs-wheel-strategy/): The pros and cons of each.
6. [Valuation Metrics](https://wheelmetrics.io/blog/valuation-metrics-wheel-strategy/): The four valuation questions, from historical multiples to PEG.
7. [Profitability Metrics](https://wheelmetrics.io/blog/profitability-metrics-wheel-strategy/): ROIC, margins, and cash conversion.
8. [Growth Metrics](https://wheelmetrics.io/blog/growth-metrics-wheel-strategy/): Revenue, EPS, and forward growth (and how to read the trajectory).
9. [Revisions and Forward Guidance](https://wheelmetrics.io/blog/revisions-forward-guidance-wheel-strategy/): Why a company can beat and still fall.
10. [Combining Fundamental and Quantitative Analysis](https://wheelmetrics.io/blog/fundamental-quantitative-analysis-wheel-strategy/): My two-stage screening process.
11. [How to Research a Stock Before Running the Wheel](https://wheelmetrics.io/blog/research-stock-before-wheel-strategy/): My six-step process.

## The Stock, Not the Option, Is the Trade

Every choice you make when running The Wheel Strategy comes down to a single question:

> _Would I own this stock for 6-12+ months if assigned?_

Make that choice first, and make it with evidence from all four fundamental pillars.

When you do this, assignment stops being the thing you're afraid of, it just becomes a transition of capital (i.e., from cash to shares).
 
If you're newer to the Wheel, start with [The Wheel Strategy: The Complete Guide](https://wheelmetrics.io/blog/wheel-strategy-guide/). 

From there, [Cash Secured Puts: The Complete Guide](https://wheelmetrics.io/blog/cash-secured-puts-complete-guide/) covers Phase 1 of the strategy, while [Covered Calls: The Complete Guide](https://wheelmetrics.io/blog/covered-calls-complete-guide/) covers Phase 2. 

If you're new to options, I'd suggest reading [Options Fundamentals: The Complete Guide](https://wheelmetrics.io/blog/options-fundamentals-complete-guide/) which will help you learn the basics.

## Frequently Asked Questions

**How do you choose stocks for the Wheel Strategy?**

Use my framework: (1) only consider stocks you'd be glad to own for 6-12+ months, (2) filter out meme stocks, high-flier growth stocks, and anything you're considering only for the premium, (3) score the survivors on valuation, profitability, growth, and analyst revisions, (4) rank them against the whole universe with a quantitative screen, (5) research the top names looking for a reason to say no, and (6) only then open the options chain to pick a strike, delta, and expiration.

**What are the best types of stocks for the Wheel Strategy?**

Profitable, growing businesses at a fair price, with analyst estimates holding steady or moving up. You want a stock that's cheap enough to give you a margin of safety, profitable enough to survive a rough stretch, and growing enough to drift higher between Wheel cycles.

**What stocks should you avoid for the Wheel Strategy?**

Avoid meme stocks, high-flier growth stocks trading at extreme valuations, stocks that have gone parabolic, stocks you only recognize as a brand, and any stock you're considering mainly because the option premium is high. The Wheel caps your upside with covered calls and leaves you exposed to the full downside through cash secured puts, so stocks prone to huge moves in either direction are a structural mismatch.

**What fundamentals matter most when screening Wheel stocks?**

Use my four pillars to evaluate stock fundamentals: valuation (is the price right?), profitability (is it a good business?), growth (is it getting bigger?), and analyst revisions plus forward guidance (where is it headed?). Useful starting bars are ROIC around 15% or higher, net margins around 10% or higher, five-year revenue growth of about 5% a year, and five-year EPS growth and forward revenue growth of about 7% a year.

**Is it better to Wheel individual stocks or ETFs?**

You can technically run the Wheel on ETFs like SPY or QQQ (the mechanics are identical), but broad ETFs tie up a lot of capital per contract and pay thin premium because diversification keeps implied volatility low. ETFs are a reasonable default if you won't do single-stock research. Individual stocks are where careful stock selection can give you a significant edge.

**How much money do you need to Wheel a stock?**

One cash secured put secures 100 shares, so the capital required is the strike price times 100. A $30 strike ties up $3,000, while a $300 strike ties up $30,000. As a sizing rule, keep any single position to 20% of your account or less. Smaller accounts often can't follow that rule perfectly, because there aren't many high-quality stocks at low share prices.

**Can I just use a stock screener to pick Wheel stocks?**

A stock screener is the right first step, but it isn't enough on its own. A quantitative screen ranks thousands of stocks quickly and without emotion, but the downside is that the quantification process compresses each business into a list of numbers. You still need to examine the businesses at the top of the quantitative screen, check for red flags the numbers don't show (litigation, governance changes, concentration risk, parabolic charts), and write down a thesis before selling a put.

**Should I pick Wheel stocks based on high option premium?**

No. High premium is the market pricing in a large expected move, so the fattest premiums tend to sit on the riskiest businesses. Pick the stock first based on quality, then screen the options on stocks that already passed. Premium should be one of the last things you evaluate, not the first.

**How many stocks should I Wheel at once?**

Most Wheel traders run 3-8 positions, sized at roughly 10-15% of the account for a standard position and no more than 20% for a high-conviction one. More importantly, every stock in the portfolio should pass the 6-12+ month ownership test.

**How often should I re-screen my Wheel stocks?**

Weekly at minimum. Prices, valuations, and analyst estimates move constantly, so the list of stocks worth Wheeling changes from week to week. A stock that passed last month can fail today if estimates are being cut or the price has run far past fair value.


## Related articles

- [How to Research a Stock Before Running The Wheel Strategy](https://wheelmetrics.io/blog/research-stock-before-wheel-strategy/)
- [Combining Fundamental and Quantitative Analysis for The Wheel Strategy](https://wheelmetrics.io/blog/fundamental-quantitative-analysis-wheel-strategy/)
- [Revisions and Forward Guidance Metrics for Wheel Strategy Stock Screening](https://wheelmetrics.io/blog/revisions-forward-guidance-wheel-strategy/)

## About the author

**Adrian Rosebrock**, Founder, WheelMetrics. Hi there, I'm Adrian Rosebrock, PhD. I believe trading and investing should be systematic, not speculative. I built WheelMetrics to share the quantitative research and frameworks behind my Wheel Strategy process. My goal is to help you make smarter, more confident trading decisions. [Connect on LinkedIn](https://www.linkedin.com/in/adrian-rosebrock/)


## Disclaimer

WheelMetrics is an educational resource, not financial advice. WheelMetrics is not a registered investment advisor, broker-dealer, or financial planner. Everything here, including articles, newsletters, stock screening results, options setups, market commentary, is for educational and informational purposes only. Options trading carries substantial risk, and you can lose some or all of your capital. You're solely responsible for your own investment decisions. Consult with a qualified financial advisor before making any trades.


---

*WheelMetrics content is educational and is not individualized financial advice. Source: https://wheelmetrics.io/blog/stock-selection-complete-guide/*

