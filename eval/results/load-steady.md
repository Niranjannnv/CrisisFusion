# Load test: steady

Measured 30 December 2026 on Linux with 4 processor cores, Python 3.13.18. Another computer will give other numbers.

- Result: nothing lost, nothing counted twice
- Messages: 10,000, sent 20 a second by 16 senders
- Workers: 50, with made-up replies that take 2 seconds. Claude was not called
- Sending took 500 s (20 messages a second)
- Everything was finished 505 s after the first message (20 a second)
- Time for the API to accept a message: half within 8 ms, 95% within 11 ms, 99% within 13 ms, slowest 26 ms
- Time from saved to finished: half within 2.01 s, 95% within 2.01 s, 99% within 4.07 s, slowest 10.02 s
- API answers: 200: 100, 202: 10,000
- Questions to the mock: 10,300 recorded, 10,300 expected
