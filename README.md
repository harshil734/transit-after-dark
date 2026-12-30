# Transit After Dark

March 2026. Updated December 2026.

[Read the case study and try the prototype](https://harshil734.github.io/transit-after-dark/)

[![The case study page, with four ideas and the decision on each](overview.png)](https://harshil734.github.io/transit-after-dark/)

For a product management class at the University of Washington, my team pitched a feature for the Transit app: live crime alerts and a "Fastest, Balanced, Safest" switch for routes. I rode buses and surveyed riders for it, and as a team we put together personas, wireframes, a roadmap and a $6.9M NPV. We didn't test whether the feature could work.

In December I ran that test with Seattle's police data and bus schedules. I'd drop the "Safest" button. I'd test a notice that tells riders before they leave when a night trip has a long wait at the transfer, and suggests a better plan when there is one.

| Idea | What the data showed | My call |
| --- | --- | --- |
| "Safest" route (team, March) | 71% of the score is property crime, and 56% of crimes against people have no published location. | Drop |
| Live crime alerts (team, March) | About 1 ride in 17 after dark would get one, which looks manageable. But the public police feeds update once a day. | Hold until an agency can supply a live feed |
| Less-waiting route (mine, December) | Cuts 5+ minutes of waiting on 4.4% of trips after dark. On average it helps if the first bus is 3 minutes late and backfires at 5. | Drop |
| Long-wait notice (mine, December) | 12.1% of trips after dark have a transfer wait of 10+ minutes. About 1 in 5 of those have a better plan with time to make the connection. For 72% I found nothing better. | [Test with riders](next-test.md) |

## What surprised me

**The "Safest" ranking is stable.** The same route wins 94% of the time when I score it on alternate weeks, against 43% by chance. A quick reliability check would have passed it. But the winner changes about 1 time in 4 if I count only crimes against people, and about 1 time in 3 if I adjust for how many buses serve each stop.

**Who it would warn people about.** Marking the fifth of stops with the most crime nearby would flag 29% of stops in the areas Seattle ranks highest priority for equity and 7% in the lowest. The middle group is flagged as often as the highest, and adjusting for service cuts the gap from 21 points to 10.

**My replacement was fragile.** It worked on the timetable, but most of its savings came from tighter connections, and it failed once the first bus ran 5 minutes late.

## What I'd change in the original pitch

- **The business case.** The $6.9M assumed 1% of 7.5 million users would pay $24.99 a year because of this one feature, and the user count was an estimate. With the same costs ($115,000 to build, $25,000 a year to run) and 10% discount rate, it breaks even at about 2,200 extra subscribers kept for five years, before app store fees. A pilot could test the sign-up rate. It couldn't test five years of retention.
- **The evidence.** We cited a 2021 New York survey. [King County Metro's 2025 survey](https://kingcounty.gov/-/media/king-county/depts/metro/documents/about/data-and-reports/2025/2025-rider-non-rider-survey.pdf) is closer to the riders we meant: 57% are satisfied with their personal safety while waiting after dark. That's up 21 points from 2024 and still the lowest of 15 items.
- **The competition table.** We gave Transit credit for crime data it doesn't have, because that was our proposal. We also said OneBusAway wasn't used internationally. [It is.](https://opentransitsoftwarefoundation.org/onebusaway/onebusaway-deployments)

## How it works

| File | What it does |
| --- | --- |
| [labels.py](labels.py) | Finds 199 pairs of places where riders can choose between direct routes, scores each by nearby crime, and re-scores on other weeks |
| [alerts.py](alerts.py) | Replays 8 weeks of police calls against 6,000 scheduled rides, half of them after dark |
| [waits.py](waits.py) | A small trip planner that compares the fastest and least-waiting options for 4,000 sample trips, delays the first bus, and looks for a way around each long wait |

Everything uses the Python 3.11+ standard library. Run the first two commands before the rest, including the tests.

```sh
python fetch.py            # downloads about 40 MB into raw/
python prepare.py raw
python labels.py
python alerts.py
python waits.py
python build_site.py
python -m unittest discover -s tests
```

The repo includes the police and King County Metro data I used. Sound Transit's terms ask that its data not be changed and republished, so `prepare.py` rebuilds that part locally. I used the schedules for Wednesday, January 13, 2027. They expire on March 26, 2027, so after that you'd need to pick a new date in `prepare.py`. Police records also get revised, so a fresh download can move the numbers.

## Limits

- I sampled by scheduled service, not ridership. Busy downtown stops probably see more alerts than I estimate.
- Waits come from the timetable. I had no record of how late buses actually ran. The better plans behind the notice still pay off on average if the first bus is 5 minutes late, but not at 10.
- Percentages for the "Safest" ranking count each set of competing routes once, so a busy corridor with many stops doesn't dominate.
- The planner found no route for 13% of the sample trips. Those count as having no long wait.
- The planner allows one transfer and won't ride past a stop and double back. Allowing that lowers the share of trips with long waits from 12% to 10%. It also leaves out the wait at the first stop, since riders can time that.
- Alerts cover 37 non-holiday weekdays in October and November 2026. I didn't check weekends.
- Police locations are rounded to the block, so distances to a stop are approximate.
- A police call is not a confirmed incident, and a missing location doesn't say why it's missing.
- "After dark" means boarding from 6 PM to midnight for alerts and starting a trip from 8 PM to midnight for waits. Until late October the sun sets after 6 PM.

## Credits

The March concept was a class project at the Foster School of Business by Courtney Klein, Elijah LaRue, Harshil Shah, Hannah Trinh and Crystal Vo. The [wireframe](docs/assets/march-wireframe.jpg) is from our deck. The December analysis, prototype and conclusions are mine. This isn't affiliated with Transit, King County Metro or Sound Transit.

Transit scheduling, geographic, and real-time data provided by permission of King County. Link schedules come from [Sound Transit](https://www.soundtransit.org/help-contacts/business-information/open-transit-data-otd), as is. The City of Seattle publishes the [crime](https://data.seattle.gov/d/tazs-3rd5), [police call](https://data.seattle.gov/d/33kz-ixgy) and [equity index](https://www.arcgis.com/home/item.html?id=3a6bcc7fa4c14c4daabdb1cd8f329758) data. Type is [Overpass](docs/assets/OFL.txt).
