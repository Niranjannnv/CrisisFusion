# Load test: burst

Measured 30 December 2026 on Linux with 4 processor cores, Python 3.13.18. Another computer will give other numbers.

- Result: nothing lost, nothing counted twice
- Messages: 10,000, sent as fast as possible by 16 senders
- Workers: 4, with made-up replies that take 0 seconds. Claude was not called
- Sending took 46 s (218 messages a second)
- Everything was finished 51 s after the first message (196 a second)
- Time for the API to accept a message: half within 71 ms, 95% within 90 ms, 99% within 100 ms, slowest 124 ms
- Time from saved to finished: half within 0.01 s, 95% within 0.01 s, 99% within 0.08 s, slowest 6.30 s
- API answers: 200: 100, 202: 10,000
- Questions to the mock: 10,300 recorded, 10,300 expected
