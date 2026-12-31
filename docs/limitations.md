# Limitations

CrisisFusion is a research prototype, written with Claude Code. **Do not use it
in a real emergency.** This page says what it cannot do and what nobody has
checked yet.

## Not measured

- **How well Claude takes out facts.** The accuracy test is ready but has never been
  run with Claude, because it costs money. The demo's replies were prepared to be
  right, so the demo says nothing about accuracy.
- **How often the right place is found.** The true places are still being checked.
- **The final test.** 100 messages are kept aside for one test at the end. It has not
  been run, and neither has the comparison with one simple Claude prompt.
- **Speed and cost with real Claude calls.**

## Measured, but provisional

- **Grouping** was measured on 76 practice reports from 17 incidents. No report was
  wrongly merged (0 of 29), but 30 of 59 duplicates were not joined. A person is asked
  about 26 of them, and nobody is told about the other 4.
- **Priority** was measured on 17 practice incidents. No urgent one was missed (0 of
  11). Of the 6 others, 3 were marked urgent. The drafted answers call all 3
  false reports, which only a person can dismiss.
- Nobody has checked the answers behind these numbers. Claude drafted the answers and
  the rules, and had read every practice message.
- Grouping was measured on drafted facts, and priority on drafted groups. Mistakes in
  earlier steps would come on top.
- The facts in the 100 messages for scoring Claude had one quick look by a person, not
  a close reading.
- **Load tests** used made-up replies on one computer. They cover saving messages and
  taking out facts, not places, incidents or boats.

## Data

- Every message is invented, mostly by Claude. Real flood messages are messier.
- Most practice messages are in English. Of the 90 for grouping, 18 are Malayalam in
  English letters, 10 Malayalam and 4 Hindi.
- The word lists have not been checked by a fluent Malayalam reader.

## Places

- Only Alappuzha district is covered, from one saved copy of OpenStreetMap. A landmark
  missing from it cannot be found.
- Each place is one point, even a long bridge.
- Comparing by sound can confuse villages with similar names.
- "Near the bridge" with no name gives no place, and so no boat.

## Voice notes

- Only computer voices were tested. Expect more mistakes with real people, noise and
  bad phone lines.
- The model listens for Malayalam only.
- An urgent recording waits until a person has listened to it.

## Boats and the dashboard

- Boats, their speed and all water routes are invented. The routes are straight lines,
  not channels a boat can use.
- A boat carries one group and stays busy until a person takes the approval back.
  Return trips are not planned.
- A report that nobody at the place has confirmed gets no boat until a person checks
  it. This avoids wasted trips, but could delay a real rescue.
- The dashboard cannot tell which waiting messages are urgent, so the longest wait
  comes first.
- A person's answer about a waiting message is final. The dashboard cannot undo it.

## Safety and privacy

- There is no login. Anyone at the computer can type any name. The programs accept
  connections only from the same computer.
- If Claude is used, message text is sent to Anthropic. Never enter real people's
  messages.
- A believable false report cannot be recognised from its text alone.
- Many limits are guesses, not expert advice: 6 hours between related messages, 3 hours
  of waiting before a group becomes more urgent, ages 12 and 60, and all distances.
  Nobody who works in flood rescue has reviewed them.

## Where it has run

- Linux with Python 3.13. "Start demo" and "Stop demo" have never been run on a real
  Windows computer, and nothing has been tried on a Mac.
- The online copy's first start on GitHub Codespaces was interrupted by the editor. The fix
  was tried in the same Linux image, not yet on GitHub itself.
- Everything runs on one computer. There is no backup and no second copy to take over.
