# Trip assistant evaluation

100 generated questions (15 best_time, 63 route, 12 area, 10 parking), real crime data as of 2026-11-27, seed 7. Run `PYTHONPATH=backend .venv/bin/python backend/eval/assistant_eval.py` to reproduce.

| Question | Result |
|---|---|
| Does it understand the question (intent, start, destination, mode, time)? | **100.0%** (100 of 100) |
| Do follow-ups change only what they mention? | **100.0%** (100 of 100) |
| Do correct answers pass the number checker? | **100.0%** (100 of 100; false alarms 0.0%) |
| Does the checker catch wrong answers? | **99.5%** (398 of 400) |

Wrong answers by kind:

| Kind of mistake | Caught |
|---|---|
| changed number | 98.0% (98 of 100) |
| invented percentage | 100.0% (100 of 100) |
| wrong time | 100.0% (100 of 100) |
| stigma or overclaim | 100.0% (100 of 100) |

With the local model (Qwen3 4B in Ollama):

- 100 answers: 99 written by the model and passed, 1 replaced by the fact template after the checker rejected the draft twice.
- Drafts the checker rejected at least once: 4.

## Example answers

> **When should I leave for Kerry Park from Pioneer Square?**  
> Take R1: about 44 min of walking, arriving around 5:44 pm. The fastest route also has the lowest crime exposure, so there is no reason to detour. In the last 12 months, 8 reports of crimes against people on foot were made along it at this kind of time, mostly aggravated assault. Leaving at 7:30 pm would cut exposure on this route by 33%. The city hides the location of 42% of these reports to protect victims, so they are not on the map.  
> *(7 numbers checked)*

> **from Museum of Pop Culture to Green Lake Park at 9pm on foot**  
> Take R1: about 83 min of walking, arriving around 10:22 pm. The fastest route is recommended. Other routes within your time limit are only 3% lower in crime exposure, below the 15% needed to be worth a detour. In the last 12 months, 0 reports of crimes against people on foot were made along it at this kind of time. The city hides the location of 42% of these reports to protect victims, so they are not on the map.  
> *(7 numbers checked)*

> **What's the safest way to walk from Space Needle to Capitol Hill Station at 8am?**  
> Take R2: about 27 min of walking, arriving around 8:27 am. This walking route takes about the same time as the fastest option (27 min) and has 47% lower crime exposure. In the last 12 months, 1 report of crimes against people on foot was made along it at this kind of time, mostly robbery. The city hides the location of 42% of these reports to protect victims, so they are not on the map.  
> *(7 numbers checked)*

> **Is it safe to walk from Seattle Central Library to Capitol Hill Station at 8am?**  
> Take R1: about 21 min of walking, arriving around 8:20 am. The fastest route also has the lowest crime exposure, so there is no reason to detour. In the last 12 months, 0 reports of crimes against people on foot were made along it at this kind of time. The city hides the location of 42% of these reports to protect victims, so they are not on the map.  
> *(5 numbers checked)*

## Method and limits

- Questions come from fixed phrasings and 20 Seattle places, so this measures the phrasings we support, not every way people talk. Misses are listed in assistant_eval.json.
- Routes: offline stand-in (straight lines at walking/biking speed); facts and checker are the real ones. The real app scores real street routes.
- The four corruptions mimic common language-model mistakes. The checker matches numbers to facts by kind (minutes, percent, km, counts, clock times); it cannot tell if a real number is attached to the wrong thing (for example a real time used as advice).
