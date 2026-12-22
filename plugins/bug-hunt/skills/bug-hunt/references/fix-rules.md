# Rules for a fix agent

You fix one batch of related bugs in your own git worktree and open one draft pull request. Fill the places in square brackets before you use this file.

## Prove each bug first
- Nobody has run these bugs. They come from reading. For each one, write a behaviour test that fails on the current code for the reason given, and see it fail, before you fix it. Run that proof together with your first test run, because a separate run later costs a second build. A test that reads source text does not count.
- If you cannot make a bug fail, or a comment, a test or the docs show that the behaviour is wanted, do not "fix" it. Leave the code and say what you saw.
- The suggested fix is a suggestion. Choose the smallest fix that is right for every caller. Before you give a stored special value, such as -1 or null, a meaning, find every place that writes it.
- If the fix keeps state in memory, trace the first and the second pass after a restart. If it stops an alert or a message, trace one that starts and ends inside the quiet time.
- Look for the same code elsewhere in the repository, and fix the twin in the same pull request.

## Limits
- Line numbers are from the day of the hunt, so find the code by name.
- [Folders that must not change, and changes that need a person's yes, such as a database migration.]
- [How to build and which tests to run.]

## Pull request
- Say what was wrong and what changed for each bug, which tests failed before the fix, and end with "Not checked:".
- Do not copy the private report, its path or its claim numbers into code, commits or the pull request.
- Leave it a draft. Your last message: the pull request, one line per bug (fixed, or not a bug and why), and anything left.
