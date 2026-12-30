# Load test: stops

Measured 30 December 2026 on Linux with 4 processor cores, Python 3.13.18. Another computer will give other numbers.

- Result: nothing lost, nothing counted twice
- Messages: 10,000, sent 40 a second by 16 senders
- Workers: 4, with made-up replies that take 0.05 seconds. Claude was not called
- Sending took 250 s (40 messages a second)
- Everything was finished 393 s after the first message (25 a second)
- Time for the API to accept a message: half within 7 ms, 95% within 66 ms, 99% within 82 ms, slowest 3,342 ms
- Time from saved to finished: half within 0.06 s, 95% within 8.31 s, 99% within 12.32 s, slowest 180.68 s
- API answers: no answer: 342, 200: 100, 202: 10,000, 503: 33
- Questions to the mock: 10,301 recorded, 10,300 expected

## What was stopped

- One worker killed, after 1,001 messages were accepted
- Queue killed, down 10 s, after 2,500 messages were accepted
- Database killed, down 10 s, after 4,501 messages were accepted
- API killed, down 10 s, after 6,500 messages were accepted
- All workers killed at once, after 8,501 messages were accepted
