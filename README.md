# MoneyFlow

Shows where money is moving, gives estimates for any US-listed company, sector or technology, and shows where a resume or major fits the job market. It runs on your Mac.

## Build it from this repository

GitHub does not accept files over 100 MB, so the finished app, the AI models and the starter figures are not in the repository. On an Apple silicon Mac with Python 3.12:

1. Run `python3.12 -m venv .venv` and `.venv/bin/python -m pip install -r requirements.txt`.
2. Put the built-in AI in place:
   - `vendor/llama`: the files of the macOS arm64 download from [llama.cpp release b13810](https://github.com/ggml-org/llama.cpp/releases/tag/b13810)
   - `vendor/model`: [Qwen3-4B-Q4_K_M.gguf](https://huggingface.co/Qwen/Qwen3-4B-GGUF) (about 2.3 GB)
   - `vendor/embed`: [bge-small-en-v1.5-q8_0.gguf](https://huggingface.co/ggml-org/bge-small-en-v1.5-Q8_0-GGUF)
3. Run `./build.sh`. It makes `dist/MoneyFlow.app` and `dist/MoneyFlow.dmg`.

To run it without building, use `.venv/bin/python app.py`. Without the starter figures, the first run reads every company from the SEC, so it takes longer than the times below. After a finished market run, `tools/build_starter.py` makes the starter file for later builds.

## Use it

1. Open `MoneyFlow.dmg` (`build.sh` makes it, see below) and drag MoneyFlow to Applications.
2. Open it, type a contact email if you want the extra SEC data below, and click **Start**. The very first opening takes about 15 seconds, and the first run takes about three minutes for about 1,500 US companies plus foreign ones, because the app comes with their figures up to 30 December 2026 and only reads what was filed since. Without a contact email it takes about seven minutes, because the app then has to ask the SEC about each company one by one. The longer after that date you install it, the more it has to read, up to about eleven minutes. You can set 20 to 3,000 companies in Settings.
3. Type a company, sector or technology in the box at the top for a target report.

**Reading the screen**
- **The map** on the Market page shows every company compared. Box size is dollars and color is the change on the year before. Click a company for its figures in plain words, or a sector's name to see only that sector. It shows what companies spent or earned, not share prices.
- **How to read**, beside a panel's title, explains that panel. Hover over an underlined term for its meaning.
- **Colors:** light mode is blue on white, with blue for rises and red for falls. Dark mode is red on black, with gray for rises and red for falls. An arrow or a sign goes with each change. The Theme button switches between automatic, light and dark.
- **Keys:** press / to search and 1 to 9 to change page.

Needs an Apple silicon Mac with macOS 13.3 or later, about 5 GB of free disk space and an internet connection.
On another person's Mac, macOS will warn that the app is from an unidentified developer. They can allow it in System Settings > Privacy & Security.

**The contact email is optional but recommended.** The SEC refuses some files to tools that do not give one. Without it there are no share prices, valuations, fund managers' holdings, private fundraising amounts, late results, large foreign companies or questions about filing text. The email stays on your Mac and is sent only to the SEC.

To have the app keep itself up to date, turn on **Open MoneyFlow when I log in** in Settings. It is off by default.

## The whole economy

The Market page also shows money that company filings cannot: who borrowed, who bought US government debt, company bonds and shares, where households put their savings, and what foreign investors bought. The figures are the Federal Reserve's Financial Accounts, which come out about ten weeks after each quarter. A separate table totals the companies whose figures are older than the rest, each group over its own matching period.

About 3,400 listed companies too small to follow one by one are added up in their own table for the last full calendar year. Those figures come from the SEC's market-wide feed and are not checked company by company. The table needs a contact email.

## No subscriptions

Everything works for free. The one paid option, reading X automatically, is an extra that is off by default. The AI and all calculations run on your Mac, and nothing is sent to a server of ours or to a cloud AI. The app reads public sources straight from your Mac, so it needs an internet connection to fetch new data. Those sites set their own speed limits, which the app keeps to by waiting between requests.

## Career insights

Open **Career**, then drop in a resume (PDF, Word or text) or pick any major. You get the jobs that fit best, hiring trends, pay, open jobs, skills worth adding and checks on the resume itself.

- **Privacy:** the resume is read in memory. It is not saved, and nothing in it is sent anywhere. The report disappears when you close the app or click **Clear**, unless you save it.
- **Check what was read.** The page lists the major, jobs and tools it found. If those are wrong, the results will be too. Scanned resumes without selectable text cannot be read.
- **Best bet is guidance**, not a prediction that you will be hired. It combines fit, job ads and pay in the US.
- **Pay** comes from the Bureau of Labor Statistics, which allows 25 requests a day. The app collects the figures a little each day in the background and keeps them, so after about two weeks of use all of them are on your Mac. A free key in Settings only makes that quicker. Pay covers all experience levels.
- **Openings per hire** estimates how many jobs are open for each person hired in the industries a major's graduates go into. It joins Census graduate outcomes with the government's job openings survey. Majors in the same broad field share one figure, and it is not your odds of being hired. Nobody publishes hires by major.
- **Companies for your major** lists 100 to 150 US-listed companies likely to employ graduates of the major, with each one's US staff, market share and sales growth. The app multiplies the company's US staff by the share of its industry's workers who hold that degree and do work that usually needs one, from the Census Bureau's 2024 survey.
  - **The ranges** come from redrawing the survey answers and staff figures 400 times. When half of the survey was used to predict the other half, ranges made this way held about 80% of the time. They do not cover how unusual one company may be.
  - **It is not a list of openings or hires.** Companies in one industry differ by size, not by who they really hire. Schools, governments, nonprofits and private companies are missing, and the page says so where they employ many graduates.
  - **Staff counts** are read from annual reports. In a check of 45 large companies, 41 were right or close. Most reports give only a worldwide figure, so the US part is estimated and marked with ~.
- **Open jobs** come from about 170 company job boards that allow automated reading. They lean towards technology and startups.

## Predictions

The **Predict** page gives the chance that something happens over a company's next four quarters: sales rising, sales rising by more than 10%, operating income rising, or spending on equipment rising. You can also type your own percentage. Company reports have the same chances and a **What if?** box, where you set the sales change and profit margin and see the result beside the app's estimate.

- **How it learns:** from what followed similar results at every company the app has read, plus past cases that come with it. Those were picked by each company's size at the time, and half of the companies later shrank, were bought or failed.
- **How it is tested:** each year from 2020 to 2025 was predicted by a version that had only seen results filed before that year. Beside each chance the app shows how often chances like it came true.
- **When it says nothing:** it could not reliably beat the usual rate for cash from operations, so it gives no chance for that and says why.
- **Limits:** it cannot foresee shocks, does not predict share prices and is not investment advice. Each chance is saved and graded once the real results are filed.

## Watchlist, comparison and holdings

- **Watchlist:** follow companies and get a Mac notification about new filings, insider trades above an amount you set, and changes of 3% or more in the app's sales estimate. It checks about every 30 minutes, only while the app is open. macOS lists these notifications under Script Editor.
- **Compare:** two to four companies on one page, over 12 months that end around the same quarter. If one of them is behind, all are compared at the newest quarter they share, and the page says so.
- **My holdings:** drop in your broker's CSV or Excel export, or type a list. You see your sectors and which companies' figures are out of date. The list stays on your computer, only tickers are looked up, and it does not say what to buy or sell. Funds are listed but not split into the companies they hold.

## What people are posting

The Market page shows two measured indexes of the mood on the US economy: the San Francisco Fed's score of newspaper coverage and the University of Michigan's survey of households. The app does not judge posts about the whole economy unless you turn that on in Settings, because in a test about 1 in 3 of the opinions it counted was wrong.

Every company report reads a sample of recent public posts (sector, technology and economy posts are misjudged too often, so they are read only if you turn that on in Settings or add saved posts), and the built-in AI marks each as favorable, unfavorable or no clear opinion. It asks two differently worded questions about each post and counts an opinion when, weighed together, the answers lean clearly one way. Where nobody in an upbeat post speaks for themselves, the post must also report that the company did well, so adverts, buying guides and launch news do not count as praise. On 14 companies kept out of tuning, 19 of 33 clear favorable calls were right, up from 27 of 66 before that check. The price is that it finds only about a third of the praise. On ten other companies it found 49 of 73 unfavorable posts, and 49 of 57 unfavorable calls were right. So the counts lean somewhat negative. Companies are searched by the names people use, such as Google rather than Alphabet. If the first 48 posts hold some opinions but not enough, it reads up to 48 more. With fewer than 20 clear opinions, no tone is shown at all.

- **Read automatically:** Bluesky, Mastodon and Hacker News, which allow it.
- **LinkedIn and X:** LinkedIn does not allow automated reading, and X only allows it for a fee. Paste posts, or add a spreadsheet of them, under **Your files**.
- **X, optional extra:** to have X read automatically, enter your own key from console.x.com in Settings. X charges your account for every post read, listed at $0.005 each on 30 December 2026. It is off by default.
- **Treat it as a rough guide.** The AI misreads some posts, people who post are not typical of the public or investors, and tone does not predict prices. Names of people who post are not stored.

## Your own files

Some sites do not allow automated tools. Download what you need yourself, then add it under **Your files**. PDF, Word, Excel, CSV, saved web pages and text all work, up to 60 MB each.

- Reports and articles are used to answer questions under **Ask**, with the page shown.
- Share price histories update that company's valuation. They are checked against the SEC's prices first.
- Bureau of Labor Statistics pay and job outlook tables fill in the Career page.

## What to know about the figures

- **Same period only.** Market and sector totals, sector comparisons and rankings use only companies whose 12 months end around the same calendar quarter, the newest one that at least two thirds of companies have filed for. A year ending in August or October counts with September.
- **Older data is flagged.** Companies that are behind are left out of those totals and listed with the date their figures end. Their own reports open with an “Older data” warning, and so do answers from the built-in AI. Outside measures that are more than a quarter behind carry an “Older data” tag. Many foreign companies file full figures with the SEC only once a year, so they are often in this group.
- **Foreign companies' latest results** are read from the documents they send the SEC. A figure is used only if the same line matches the company's filed yearly total. That brought back 82 of 226 foreign companies, including TSMC, Honda and Novartis. Another 13, such as Stellantis, gain half-year figures but still count as older. The rest, such as Toyota and ASML, stay flagged as older.
- **Questions about filings:** the AI reads the newest yearly and quarterly report, tables included, and cites the passage. If it cannot word an answer that passes the checks, it quotes the filing. It can still miss a detail or show a related row, so read the label on the figure.
- **Left-out figures:** some filings contain slips, such as a wrong sign, unit or period. The app leaves those figures out and lists them on the company's page.
- **No double counting:** a listed company that a listed parent already includes in its own figures is left out of totals. The page names each one.

- **Estimates:** each one states how far off that method was on past data. Revenue is the most reliable. Profit and cash are much less certain.
- **Share prices** come from SEC files, which run two to six weeks behind. If a director or officer has reported a newer trade, or a newer planned sale, the app uses that price instead and says so. Type a current price on a company's page to update its valuation.
- **Fund managers' holdings** are quarterly and reported up to 45 days late. No change is shown when a merger or new share ID makes two quarters impossible to compare.
- **Foreign companies'** figures are converted to dollars at the latest US Treasury rate, and some do not label their equipment spending in a way the app can read.

## Windows

`build_windows.ps1` builds a Windows version, and has to be run on a Windows PC with Python 3.12. The code has been checked for Windows faults, but it has never been run on Windows.

## Where things are kept

`~/Library/Application Support/MoneyFlow` holds the database, backups, settings and logs. Delete that folder to start over.

## Work on it

- `sec.py`: company filings. `market.py`: share prices, valuation and fund holdings. `sources.py`: everything else. `discover.py`: finds new sources.
- `forecast.py`: estimates and scoring. `periods.py`: which quarter a figure belongs to. `predict.py`: chances and their tests. `improve.py`: self-repair and learning. `analysis.py`: reports.
- `quality.py`: checks filed figures for slips. `careers.py`: resume and major insights. `hires.py`: openings per hire. `employers.py`: companies likely to employ each major. `staff.py`: headcounts from annual reports. `posts.py`: public posts. `statement.py`: which of two filed figures is the total. `insiders.py`: directors' and officers' trades. `story.py`: the sentences used in summaries. `documents.py`: files you add.
- `results.py`: foreign companies' results documents. `watch.py`: watchlist and notifications. `compare.py`: side by side. `own.py`: your holdings. `starter.py`: the figures that come with the app.
- `llm.py`: the built-in AI and its figure checks. `passages.py`: search inside filings. `autostart.py`: opening at login.
- `.venv/bin/python -m pytest tests` runs the offline tests. `tests/check_*.py` test live sources.
- `tools/build_careers.py`, `tools/build_grads.py` and `tools/build_fields.py` rebuild the job and major data in `moneyflow/data`. `tools/build_past.py` rebuilds the past cases for predictions, and `tools/build_starter.py` the starter figures.
- `./build.sh` rebuilds the app. It needs `vendor/llama` (llama.cpp b13810), `vendor/model` (Qwen3-4B-Q4_K_M.gguf) and `vendor/embed` (bge-small-en-v1.5-q8_0.gguf).

## Data credits

Includes information from O*NET 31.1 by the US Department of Labor, Employment and Training Administration, used under CC BY 4.0 and modified. Job ad trends are from Indeed Hiring Lab, CC BY 4.0. Major outcomes are from the Federal Reserve Bank of New York and the College Scorecard, industries of graduates from the Census Bureau's Post-Secondary Employment Outcomes and American Community Survey 2024, links between majors and jobs from NCES and BLS, and pay from the Bureau of Labor Statistics. None of them endorses this app.

Information only, not investment or career advice.
