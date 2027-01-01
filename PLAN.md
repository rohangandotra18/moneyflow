# Money-flow analyzer: build plan (version 2)

Status: proposed, nothing built. Sources were tested on 2026-12-30.
Changed from version 1: many more sources, a built-in AI model, and self-repair and self-improvement as core parts.

## 1. What you get

A Mac app. Open it, click **Start**, and it collects, analyzes, checks its own accuracy and improves. After setup it needs no Claude, ChatGPT, developer or paid service.

- **Whole market:** where money is moving, through which channel, and which companies account for it.
- **Target:** type a company, sector or technology and get a full report with estimates.
- **Ask:** plain-language questions answered from the collected data, with source links.

## 2. Channels of money

| Channel | Main sources |
|---|---|
| Company investment, acquisitions, buybacks, debt | SEC filings data, 8-K deal announcements |
| Government contracts | USAspending (US), TED (EU), Contracts Finder (UK) |
| Public research money | NIH, NSF |
| Private fundraising | SEC Form D, funding headlines |
| Institutional holdings | SEC 13F |
| Cross-border holdings | US Treasury foreign holdings (TIC) |
| Banking and government cash | FDIC, Treasury, New York Fed |
| Crypto | DefiLlama |

Leading signals, which are not dollars:

| Signal | Main sources |
|---|---|
| Hiring | Greenhouse, Lever, Ashby, SmartRecruiters, BLS |
| Technology momentum | arXiv, DOAJ, GitHub, Hacker News |
| Drug pipelines | ClinicalTrials.gov |
| Policy and influence | Federal Register, US lobbying disclosures |
| Market activity | CFTC futures positions, FINRA short-sale volume |
| Attention | Google News headlines, Wikipedia page views |
| World economy | World Bank, Eurostat, ECB, DBnomics (many national and international providers) |
| Company identity matching | GLEIF, Wikidata |

Rules:

- Channels are never added into one total, because the same dollar can appear in several.
- Dollar flows and signals are displayed separately.
- Every figure shows its source, period and age. No public source shows every transaction.

## 3. Source test results

Every source in section 2 returned a response. 13F was only searched, not parsed.

| Not in the core | Why | Handling |
|---|---|---|
| OECD, IMF direct | Refused automated access | Use DBnomics where it carries the series |
| US Census trade, US patents | Free key required | Optional setting |
| OpenAlex | Small shared daily allowance without a key | Replaced by DOAJ in version 0.4 |
| European company filings (filings.xbrl.org) | Timed out twice | Retry during the build |
| BIS | Unavailable (503) | Retry during the build |
| Yahoo analyst estimates, Stooq | Login or browser check | Not used |
| Yahoo prices | Worked, but unofficial | Optional; check terms first |
| LinkedIn, Indeed, paid research | Not open to scraping | Not used |

Most company-level detail is therefore still US-listed companies.

## 4. The built-in AI model

- **Model:** Qwen3-4B, 2.5 GB, Apache 2.0 licence. It runs on the computer through llama.cpp. This Mac (M3 Pro, 18 GB) should handle it; speed is measured in step 5.
- **Search:** a small embedding model (bge-small, MIT licence) finds relevant passages.
- **Jobs:** read filings and headlines, classify deals, link technologies to companies, explain results, answer questions, propose repairs.
- **Limits:** it never supplies a number. Figures come from stored data and calculations. A sentence containing a figure that is not in the data is rejected.
- A 4B model makes more mistakes than a large cloud model, so the app still works with it switched off.

The model is either bundled (larger download) or fetched once at first run. Bundling is the default, to keep "download and click Start" true.

## 5. Self-sustaining

| Problem | What the app does alone |
|---|---|
| Crash, sleep, no internet | Resumes from the last checkpoint |
| Source down or limiting requests | Backs off, uses a fallback, marks data stale |
| Source renames or moves a field | Proposes a new mapping, tests it against stored history, and adopts it only if known values still match |
| Source disappears | Pauses it, lowers confidence in affected results, uses the remaining sources |
| Damaged database | Restores the latest good backup |
| Disk filling up | Compresses and trims old raw data within a set limit |

While open it refreshes on its own schedule. Starting at login is an optional switch, off by default.

## 6. Self-improving

Improvement means measured accuracy, not the app changing at random.

1. **Record:** every forecast is saved with its date, inputs and model version, and cannot be edited.
2. **Score:** when real results are filed, the app calculates its error and whether its range was honest.
3. **Compete:** several forecasting methods run side by side, including a plain "same as last year" one. Weights shift toward what has worked for that sector.
4. **Test signals:** the app checks whether hiring, contracts or research activity actually predicted later results. Signals that do not help lose weight.
5. **Promote carefully:** a new version replaces the current one only if it wins on data it has not seen. It is rolled back if live results get worse.
6. **Widen the search:** it finds new company job boards, investor pages, feeds, search terms and DBnomics series, tests them for a trial period, then keeps or drops them.
7. **Learn from you:** corrections such as "not a robotics company" are remembered.

It starts with experience: SEC data records when each figure was filed, so it can replay past years using only what was known then.

An **Improvement log** shows each change, the evidence, and an Undo button.

## 7. What it will not do by itself

- **Rewrite its own program code.** It may change mappings, weights, search terms and source lists. Unreviewed self-written code could silently corrupt results or expose your computer.
- **Bypass** logins, paywalls or bot checks, create accounts, or trade.
- **Resist** being closed or removed.
- **Fix everything forever.** A major macOS change or a complete redesign of a source may need a new app version. The app says what broke and keeps the rest running.

## 8. Estimates

- **Company:** revenue, operating income, investment and free cash flow for 4 quarters and 2 years, as low / base / high, with past error shown.
- **Sector:** built up from its companies, with coverage stated.
- **Technology:** exposed companies, contracts, grants, raises, hiring and research momentum. A mention is not revenue. Published market sizes appear only with a citation.
- The app reports evidence and uncertainty. It gives no buy or sell instructions.

## 9. Design

- Python 3.12 engine, one module per source behind a common interface.
- SQLite for data, forecasts and the improvement log. Raw responses are kept for tracing.
- Local dashboard in a native window, reachable only from this computer.
- PyInstaller Mac app for Apple silicon.
- Text from the internet is treated as data only. The AI model has no ability to run commands, and new sources must pass address and format checks.
- The SEC refused an unidentified request for its ticker list, so first run asks for a contact email. It is stored locally and sent only to the SEC.

Known data traps: companies use different tags for the same item, fiscal years do not line up, filings get restated, and awards differ from payments. Each has its own test.

## 10. Build order

| Step | Work | Done when |
|---|---|---|
| 1 | SEC data, storage, metric mapping | 20 large companies match their filed reports |
| 2 | Forecasts, scoring, competing methods | Replay of past years shows error against the plain method |
| 3 | Money channels | Each source passes a live and an offline test |
| 4 | Signals and company matching | Matches checked on a hand-labelled sample |
| 5 | Built-in AI model | Runs offline; invented figures are rejected in tests |
| 6 | Self-repair | Survives forced quit, no network, a damaged database and a renamed field |
| 7 | Self-improvement and log | Good changes adopted, planted bad ones rejected, Undo works |
| 8 | Dashboard and Start button | Whole-market and Target runs work from first launch |
| 9 | Mac app | Opens on an account without developer tools, with no outside AI |

Later: Windows, more non-US company filings, optional keys.

## 11. Costs

- No subscription or paid service is needed.
- About 3 GB or more of disk for the app and model, plus collected data.
- Without a paid Apple Developer membership, other people's Macs will warn before opening the app.

## 12. What was built (version 0.2, 2026-12-30)

All steps are built. Differences from the plan:

- **Valuation:** built from SEC price files, which run two to six weeks behind. The free live price sites checked refuse automated tools.
- **European and other foreign companies:** read from their annual reports to the SEC. The separate European filings site (filings.xbrl.org) did not answer, so companies that do not file with the SEC are not covered.
- **Finding new sources:** adds job boards, US statistics series and companies' own news feeds. Each starts on trial. Many company sites offer no feed. It does not invent readers for unknown kinds of site.
- **Bank for International Settlements credit:** the code is in place but shows nothing, because the only copy that answered stops in 2024.
- **Optional data keys:** Census and patent data need the user's own keys and were left out.
- **Windows:** the code and a build script exist, but nobody has run them on Windows.

Accuracy on past data, full year, typical (median) miss for companies that report quarterly, against repeating last year:

| Estimate | MoneyFlow | Last year repeated |
|---|---|---|
| Revenue | 5.2% | 8.5% |
| Operating income | 18.9% | 20.6% |
| Operating cash flow | 18.4% | 19.5% |
| Equipment and buildings | 17.6% | 17.2% |

The app uses the blend for a company only where it did better on that company's past, and otherwise repeats last year.


## 13. What changed in version 0.3 (2026-12-30)

- **Companies:** 500 US companies by default (was 200), plus about 100 foreign ones. In 2025 the 500 made about 84% of the investment and buybacks that 5,015 companies reported.
- **Speed:** companies load at about 3 a second, and later runs skip those with nothing new. Company reports take about 13 seconds (was 35).
- **Accuracy:** figures with a wrong sign or unit are left out, quarters are worked out only from matching versions of a report, and past results are scaled after spin-offs and mergers. Operating cash estimates for banks were dropped because they were not useful.
- **Added:** your own files, and career insights for resumes and 392 majors.

Accuracy on past data, full year, typical miss, tested on 500 companies:

| Estimate | MoneyFlow | Last year repeated |
|---|---|---|
| Revenue | 5.2% | 8.6% |
| Operating income | 19.7% | 22.4% |
| Operating cash flow | 17.7% | 19.1% |
| Equipment and buildings | 18.7% | 18.2% |

For companies that report only once a year, only revenue is clearly better than repeating last year (10.3% against 13.7%).

Resume matching: 25 of 26 made-up resumes put a right job first, and all 26 had one in the top three. Some of those were used while tuning, so real results will be lower. Given only task descriptions it had not seen, the exact job was in the top three about half the time.

**Openings per hire (added later the same day).** Each major's figure weights the job openings survey (BLS JOLTS) by the industries its graduates work in a year after graduating (Census PSEO). 381 of 392 majors have one. The Census only gives industries for broad fields, so related majors share a figure. If the BLS limit is reached, the app uses a dated copy that ends in December 2024 and says so.

**Built-in AI.** It now answers from the report's checked figures first and reads filings only if those do not cover the question. A figure given to the wrong company, two answers that clash, buy or sell advice and share price predictions are all blocked.

## 14. What changed in version 0.4 (2026-12-30)

- **Summaries:** the app now writes every sentence from its own figures. The built-in AI only picks four or five of them, so it cannot join two facts into a claim neither supports. Each sentence names whose figure it is, the period and what it is a share of.
- **Estimate ranges:** for companies whose results often fell outside past ranges, the range is now wider and the report says so. Quarters and full years are judged separately. On later results not used to set the ranges, full-year revenue ranges held 88% of results (was 84%), and companies where fewer than half fell inside went from 15% to 12%.
- **Coverage:** 1,000 US companies by default (was 500), up to 3,000. 23 sectors (was 17), which splits banks, insurers and investment firms and adds food, mining, construction and travel.
- **Wider scope:** directors' and officers' own trades (SEC Forms 3, 4 and 5), Treasury borrowing, US house prices and investment abroad for every country.
- **Public posts:** Bluesky, Mastodon and Hacker News are read automatically. X and LinkedIn work only through posts the user adds, because X charges for automated reading and LinkedIn forbids it. Reading X through its paid interface with the user's own key is an optional extra, off by default.
- **Nothing depends on a paid or metered service:** OpenAlex, which gives each network a small daily budget, was replaced by DOAJ. Pay figures are collected a little each day and kept.
- **Left out on purpose:** scraping X, LinkedIn, Reddit or StockTwits, because their rules forbid it.

Tone of posts, tested once on 98 posts not seen before and labelled first: 37 were counted as opinions and 30 of those were right. 9 of 23 clear opinions were missed. Name rules for Ford, Uber, the stock market and the economy were added after that test and are not reflected in it.

**Older data and like-for-like periods (added the same day).** Totals and comparisons used to mix each company's newest 12 months, which could end up to three quarters apart. They now use one shared quarter. On the test run that was September 2026: 927 companies counted and 226 were left out and listed. Software's share of investment was 28.5% on this basis, against 24.8% when periods were mixed.

**Predictions (added the same day).** A logistic model of past forecasts and each company's usual surprises, written without outside libraries. Tested year by year, 2021 to 2025, on about 15,700 past cases for sales and similar numbers for the others:

| Question | Better than the usual rate by (squared error) | Years better | Used |
|---|---|---|---|
| Sales rise | 13% | 5 of 5 | Yes |
| Sales rise by more than 10% | 21% | 5 of 5 | Yes |
| Equipment spending rises | 8% | 5 of 5 | Yes |
| Operating income rises | 1% | 3 of 5 | No |
| Cash from operations rises | 1% | 4 of 5 | No |

Correcting the chances with earlier years' results was tried and dropped: 2021's rebound made later years worse.

## 15. What changed in version 0.5 (2026-12-30)

- **Predictions tested on companies that failed or shrank.** Past cases now come from companies chosen by their size two years earlier: 1,664 of them, of which 832 have since dropped out. The predictions still beat the usual rate for the ones that dropped out.
- **Operating income can now be predicted.** Comparing a company's cash with its reported profit was the input that helped. Cash from operations is still too weak to show. Contracts covered only 75 companies, insider trades helped sales slightly, and there is no archive of past job listings to test hiring with, so none of those three is used.

| Question | Better than the usual rate by (squared error) | Years better, 2020 to 2025 | Used |
|---|---|---|---|
| Sales rise | 11% | 5 of 6 | Yes |
| Sales rise by more than 10% | 16% | 5 of 6 | Yes |
| Operating income rises | 7% | 6 of 6 | Yes |
| Equipment spending rises | 12% | 6 of 6 | Yes |
| Cash from operations rises | 2% | 6 of 6 | No |

- **Foreign companies' results documents (6-K).** A line is accepted only if it matches the filed yearly total within 0.3%. 71 of the 226 left-out companies passed, a third of that group's investment by value. Where the SEC also had a tagged figure for the same period, 199 of 200 agreed. Most of the rest do not publish spending by quarter, or their documents could not be read.
- **Tone of posts.** Each post is now judged by two differently worded questions. On 68 labelled posts not used for tuning it found 14 of 19 clear opinions (was 10), but 18 of the 24 it counted were right (was 14 of 15). It finds more and is wrong more often.
- **Added:** watchlist with notifications, side-by-side comparison, holdings, and starter figures (82 MB) that cut the first run from about eleven minutes to three.

## 16. What changed in version 0.6 (2026-12-30)

- **Look:** a terminal layout with a side menu, a moving strip of the biggest spending changes, headline figures, and panels in two columns. Blue on white in light mode, red on black in dark mode.
- **Map of every company:** sized by investment, sales or cash paid to shareholders, and colored by the change on the year before. Its totals equal the report's totals.
- **Explanations:** "How to read" on the main panels and meanings for financial terms.
- **Fixed:** adding a resume, a file or a company before the first market run made the app skip its packed figures, so the first run took about 15 minutes. The packed figures are now loaded unless the app has already read 200 companies itself.
- **Weakest part:** the tone of public posts. Samples are small and the AI misjudges some posts, so the panel now says so and sits near the bottom of the Market page.

## 17. What changed in version 0.7 (2026-12-30)

- **Public posts:** each opinion must pass a stricter check that it is about the subject. On 68 labeled posts held back from tuning, 15 of 17 counted opinions were right, none the wrong way round, and 13 of 19 clear opinions were found. Below 20 opinions no tone is shown.
- **Foreign companies:** 82 of 226 now reach the shared quarter (71 before), and 13 more have half-year figures. Profit and cash keep the sign printed in the document.
- **Share prices:** a newer price is taken from Forms 4 and 144 when there is one. A move of more than 15% needs a second report that agrees.
- **Openings per hire:** the BLS survey is requested before anything else that uses the daily allowance. The older copy is only a fallback.
- **Built-in AI:** a dollar figure must belong to the sector it is credited to. A named company is called a customer, supplier or rival only if a source line says so, and an answer about something else counts as no answer.
- **Tested and left out:** a chance that cash will rise. The best of five methods was right 61% of the time, against 58% for the usual answer.
- **Windows:** text files now name their encoding. Still never run on Windows.

## 18. What changed in version 0.8 (2026-12-31)

- **Checked against companies' own earnings releases**, a source the app does not read figures from. Two random samples: revenue matched in 219 of 225 and 199 of 208 companies, net income in 219 of 224 and 202 of 207. The remaining revenue gaps are releases that do not print one comparable total, or the difference of 0.03% at Duke Energy.
- **Wrong revenue fixed.** Some companies file two revenue figures. The app now reads the filing's own income statement when they disagree and uses the one printed there (`statement.py`). This changed American Express, SoFi, Flowserve, NetApp, Republic Services, Sempra and Molson Coors.
- **Banks without a filed total** now use net interest income plus other income, from the same filing. This gave Truist, M&T, Fifth Third, Regions and others a current figure.
- **Mood on the economy** comes from two measured indexes instead of the AI's reading of posts, which was right for 17 of 26 opinions on a fresh labeled set. A stricter question did no better, so the feature is off by default for the whole market.
- **Posts are read faster:** one question now settles most of them (1.0 against 1.75 seconds each, with 39 of 40 verdicts unchanged).
- **The 12-month total now uses the same label as the quarters.** It chose its own before, so American Express still showed $43.9 billion for the year after its quarters were corrected.
- **Three more kinds of filing slip are caught** (`quality.py`): a full year's figure labeled as one quarter (17 companies), one quarter's figure labeled as a full year (83 companies), and combined or adjusted figures that a company's later reports do not use (8 companies). Proxy statements are no longer read for figures, because they use their own measures of profit.
- **Totals checked against quarters for every company:** 4,856 of 4,931 twelve-month totals equal the last four quarters to within 2%. The largest remaining gaps are mostly companies that split or sold a business, where last year is scaled to the company's new shape on purpose.
- **No dollar counted twice.** Ten to twelve listed companies are counted in full inside a listed parent (MPLX in Marathon Petroleum, Mobileye in Intel). They are left out of totals while the parent is in them, and the page names them. Each parent was checked in its own filings; Western Midstream and Corebridge are not consolidated, so they stay. This was about 0.3% of all investment. The list is fixed in the code (`INSIDE`), so a new listed subsidiary has to be added by hand.
- **Government contracts in every sector report.** The contracts site refuses three-digit industry codes, so 14 sectors, Energy and Health care among them, had none before.
- **Real jumps are kept.** The filing-slip check used to discard a sudden rise in sales even when later filings confirmed it (Joby, Keros).
- **Revenue for more companies:** two more labels, used by some utilities and private credit funds, count as revenue when no usual total is filed.

## 19. What changed in version 0.9 (2026-12-31)

- **Companies for every major.** All 392 majors list 100 to 150 US-listed companies likely to employ their graduates. A company's estimate is its US staff times the share of its industry's workers who hold the degree and do work that usually needs one (American Community Survey 2024, 3.4 million people read, 245 industries).
- **Ranges by resampling.** Survey answers, US staff shares and companies are redrawn 400 times. The first ranges were too narrow: made from half of the survey, they held for 62% of the other half instead of 80%. Allowing for uneven survey weights (a factor of 2.2) brought that to about 80%, in small and large fields alike. For small majors the typical gap between the halves was still 56%.
- **Headcounts** are read from annual reports (`staff.py`), because the SEC's data feed has none. A count far out of line with sales is replaced by an estimate from sales. By hand, 41 of 45 large companies were right or close.
- **US staff.** 253 reports state it. For the rest it comes from similar companies, and the page marks it with ~. Large IT services firms with most staff abroad are treated separately.
- **A check that caught errors:** followed companies' staff may not add up to more than the industry's whole workforce. Where it did, estimates are scaled down.
- **500 more companies.** The market list was picked by spending under the usual labels, so it missed Verizon, Morgan Stanley, Progressive, NextEra, Dominion, Prologis and others. It now also adds the largest by sales and cash, and reads eight rarer labels for equipment spending. 1,484 companies are in the totals, up from 1,015.
- **Seven more subsidiaries left out of totals** because a listed parent includes them, each checked in the parent's filing.
- **Limits:** companies in one industry differ by size, not by who they really hire. Schools, governments, nonprofits, private firms and foreign companies are not listed.

## 20. What changed in version 0.10 (2026-12-31): the whole economy

- **Coverage measured.** By sales, the companies followed make up 96% of the listed companies that report sales to the SEC in US accounting labels (94% are in the totals). About 3,000 smaller ones are not followed; none had sales above $2.3 billion in 2025. Any of them can still be looked up as a target.
- **The rest of the economy** (`economy.py`): households, government, private businesses, banks, funds and foreign investors, from the Federal Reserve's Financial Accounts, for the same 12 months as the company figures. A market is refused if its buyers do not add up to its total.
- **An outside check caught a mistake.** The first government borrowing figure, $2.5 trillion, included what the government owes its own staff's pension funds. Debt sold to investors was $2.05 trillion; the Treasury's own count of public debt rose $2.15 trillion.
- **Companies with older figures** are now totalled in their own table, by the quarter their figures end in. They stay out of the main totals: about 100 report too little between annual reports, and about 60 have a spending line that cannot be confirmed.
- **Questions about one country** are answered in the app's own sentences. The built-in AI had given Japan and China the total for all foreign holders of US debt.
- **Limits:** the accounts are quarterly and get revised. "Households" also includes nonprofits and whatever cannot be traced to another group. Private companies appear only as a group, never by name.

## 21. What changed in version 0.11 (2026-12-31)

- **Smaller companies.** 3,395 listed companies too small to follow are added up for 2025 against 2024, counting only those with both years: $905 billion of sales, $125 billion invested. Kept out of the main totals because the period differs.
- **A new-year fault fixed before it struck.** From 1 January the app would have picked its companies from annual figures for the year just ended, which almost none have filed. It now uses the last year nearly all have filed. Checked by running with the date set to 5 January 2027.
- **Faster comparisons.** The fitted prediction models are kept until the next market run instead of being refitted whenever any company is read. First-time comparisons of two or three companies took 3 to 6 seconds in most tests, against 25 before; one took 19.
- **Posts about industries, technologies and the economy are off by default.** In a fresh check most opinions counted for banks were not about banks ("banking on a pardon"). For companies the counts stay, without a "mostly negative" verdict, because the AI misses praise more often than complaints.

## 22. What changed in version 0.12 (2026-12-31)

- **Names lead to the right company.** The SEC's search box leaves out some parents: "Wells Fargo" was not found, "Goldman Sachs" opened a small lending fund and "Coca-Cola" a bottler. The app now prefers the biggest listed company of that name and knows common nicknames. 73 of 74 everyday names open the right company; the other, Warner Bros., is no longer on the SEC's list.
- **Subjects are not opened as small companies.** With "Detect type", "lithium" or "quantum computing" now means the technology.
- **More answers from filings.** If the first five passages hold no answer, the AI reads short extracts of the next best eleven. Headcounts already on file are given to it directly. A question about a filing takes about 15 to 30 seconds; one about the report's own figures about 4.
- **Fewer muddled answers.** A figure for one customer cannot be given to several, last year's figure cannot pass as another item, and the thing asked about must appear in the cited passage. When a check fails, the app quotes the filing instead.
- **Tried and dropped:** catching more praise in company posts. It worked on the posts it was tuned with, but on four new companies only one of three was right.

## 23. What changed in version 0.13 (2026-12-31)

The built-in AI often said a filing had no answer when it did. On 19 answerable test questions it got 10 right.

- **Tables keep their meaning.** Most answers sit in tables, which used to be cut into loose lines. Every row now carries its name, and every figure its year, period and unit, found by its place in the grid. Checked against the companies' own machine-readable figures in 14 annual reports: 4,658 of 4,852 had the same year, and nearly all of a sample of the rest were different items that share a value.
- **Search by row and sentence.** The app also scores single rows and sentences, and knows the words filings use: "other countries" for outside the US, "demand creation" for advertising, "workforce" for people.
- **Stricter about what a figure is.** A table figure must be given with its own row, period and part of the company. If not, the app quotes the labelled row. A quarter cannot pass as a year, and a name in the question must be in the cited passage.
- **Fewer right answers thrown away.** Checks that mistook "U.S." for the end of a sentence, or a whole table for one sentence, are fixed.
- **Results.** 84 questions on 19 companies. On nine companies when first asked: 19 of 24 and 13 of 16. After fixing what those showed, 79 of 84.
- **Still missed:** Walmart US grocery sales (it shows Sam's Club's, labelled), Boeing's yearly deliveries, Home Depot's number of transactions, Lockheed Martin's share of sales to the US government, and Adobe's sales outside the US (it lists the regions).

Filings indexed by an older version are read again the first time a question is asked about that company.

**0.13.1:** files you add no longer push the filing's best passages out of the AI's first read, which left "How much revenue does Apple get from China?" blank. If the filings cannot be read at that moment, the answer now says so. A year printed above a block of rows is now put on every figure below it (Nike's 2025 inventory had been given as 2026's), units in a row's own name such as "($B)" and "(000s)" are used, and the app drops a sentence that puts one year's figure inside another's or names a quarter the filing does not.

**0.13.2:** when the AI gives a right answer but copies its supporting quote badly, each sentence is now checked against the filing by itself. Supported sentences are kept and the rest dropped. Before, the whole answer was thrown away, which left one test question blank in 2 of 6 tries.

## 24. What changed in version 0.14 (2026-12-31)

The five filing questions 0.13 still missed had shared causes, not five separate ones.

- **Search.** "U.S." was cut into single letters and ignored. It now counts as a word. The company's own name counts for little, because filings say "we". A table row is scored together with its table's title, and a row named exactly for what was asked, or a sentence that counts it ("9,805 properties"), ranks higher. "How much" favours lines with money, and "what share" lines with percentages.
- **Finished years.** A question about a finished year is answered from the yearly report. Quarterly reports only hold parts of it.
- **Tables.** Columns named by number (737, 767) are read as headings, doubled percent signs are joined, and revenue per room is no longer given in millions.
- **Sales outside the US.** If a company only splits sales by region, the app writes the full split itself and says there is no US-only figure.
- **New checks.** The app drops an all-time total given as one year's, an increase given as the amount, a brand's figure given as the company's, one division's share given as the whole company's, and an answer about something the cited passage never mentions.
- **Parts and wholes.** Asked for all fuel, a jet-fuel figure is replaced by the yearly report's own "Fuel" line. A division's table is no longer quoted for the whole company. What a filing says it "also had", such as planned hotels, is not counted as included.
- **Company names.** The SEC writes "LOWES" for Lowe's, so right answers were thrown away as being about someone else. Fixed for every name with an apostrophe.
- **Counts in units.** Rows marked "(in units)", such as aircraft deliveries, are no longer given in millions.
- **No early stop.** If the AI says the exact number is not specified, the app looks through the next passages.
- **First tries on unseen companies.** 21 of 25 (Starbucks, Tesla, Target, Chevron, Marriott), 18 of 20 (FedEx, Hershey, Cisco, Southwest) and 15 of 20 (General Dynamics, Hilton, American Airlines, Lowe's). Each round's misses were fixed before the next. Three of the last five had one cause, the Lowe's name.

## 25. What changed in version 0.15 (2026-12-31)

- **Units in filing tables.** Some tables were stored a thousand times too small: a note about one table ("all amounts are reported in thousands") was applied to a whole report, as in Newmont's. The app now uses the size that each filing tags on its own figures, follows tables that change unit partway down, and leaves amounts per car, share awards and prices alone. Checked on 45 companies: about 55,000 dollar figures agree with the tags, 33 differ, and 713 show no unit. The differences looked at are counts of shares, packages or customers that happen to equal a dollar figure.
- **Added details.** After the first figure, a later sentence is kept only if it brings a new figure from the filing and does not guess.
- **Rows named for what was asked** ("Copper", "Diabetes Care", "Client incentives") are looked up across the whole report and overrule an AI answer about something beside it.
- **Wider parts** are labelled: if the filing only has "Construction & Forestry", the answer says it covers more than was asked.
- **New holding companies.** A company that has just moved under a new parent (Sysco, December 2026) is read from the record its own notice names, until the new one files results.
- **Results.** 234 questions on 49 companies: all have the right main figure after fixes. On the first try, 26 of 30 were right on six new companies, then 23 of 25 on five more (three of those 23 counted by hand, because the reference answers were too exact). The first-try figure is the better guide. 274 automated tests pass.
- **Still open.** The AI can still be wrong or blank. Windows has never been run.

## 26. What changed in version 0.16 (2027-01-01)

- **Posts no longer lean negative.** Praise had to pass three separate checks, so most of it was dropped. The AI now answers two questions, and how sure it is of each is averaged. Measured on 600 posts labelled by hand before seeing the AI's answers:

| | Before | Now |
|---|---|---|
| Six companies kept out of tuning: favorable posts found | 2 of 10 | 7 of 10 |
| Same six: unfavorable posts found | 34 of 50 | 30 of 50 |
| Four more unseen companies: favorable found | not run | 8 of 12 |
| Same four: unfavorable found | not run | 19 of 23 |

- **Still weak:** on those ten companies 15 of 25 favorable calls and 49 of 57 unfavorable calls were right. Before, on the first six, 2 of 2 and 34 of 37 were. Posts too unclear to label either way were left out of these counts. An extra question to weed out wrong praise was tried and dropped, because it threw away most real praise.
- **Search names.** Companies are searched by the names people use. Costco went from 4 usable posts to 301, and Spotify from none to 243.
- **Faster.** About 25 seconds for 40 posts, down from about 45.
- Posts about the whole economy keep the older, stricter checks and stay off by default.
- **Adverts:** gift-card offers, limited-time deals and lookbooks are dropped before judging. The first packaged test had counted two as praise for Nike.
- **Packaged test:** run from empty without a contact email. Every step finished. The first market report took about 7 minutes, against a little over 3 with an email in 0.15.
- 278 automated tests pass.

## 27. What changed in version 0.17 (2027-01-01)

- **Fewer wrong favorable calls.** Most were adverts, "5 best" lists or launch news. An upbeat post now counts only if the writer speaks for themselves, or if it reports that the company did well (a record, an award, higher sales).
- **Measured on 814 posts about 14 companies not used for tuning.** Every favorable call by either version was mixed with 110 other posts and labelled by hand without seeing the verdicts:

| | 0.16 | 0.17 |
|---|---|---|
| Wrong favorable calls | 39 | 14 |
| Right favorable calls | 27 | 19 |
| Unclear, left out | 20 | 11 |
| Share of all praise found (rough estimate) | 45% | 30% |

- **The cost:** more praise is missed, so the counts lean somewhat negative. The app now says so beside the counts.
- **Names that are not the company:** Derek Lowe, Steve Marriott, Trixie Mattel and chipotle peppers no longer count as Lowe's, Marriott, Mattel and Chipotle. This came after the measurement above, so its effect on new posts is not measured.
- A further question, asking what the praise was about, was tried and dropped. It gave the same answer for every post.
- One cut-off answer from the AI no longer stops the whole reading. Amazon is always searched as "Amazon".
- **Packaged test:** run from empty without a contact email. Every step finished. The first market report took about 7 minutes. Reading 96 posts each, Disney came out 3 favorable and 20 unfavorable, Nike 7 and 25. No adverts were among the favorable examples shown.
- 282 automated tests pass.
