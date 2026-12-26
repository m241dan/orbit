Prove finding {finding} of the review of commit {commit}

The {lens} reported this {severity} finding about commit {commit}, which your copy of the
repository is at:

{finding} · {lens} · {severity} · {kind}: {title}

{body}

Reproduce it at that commit. A rule goes first: if a linter the project already has can catch
the bug, put the rule's files in {spec}/lint/, with one example it must flag, named flag.<ext>,
and one it must accept, named accept.<ext>. Otherwise, write a test that fails on an assertion,
in {spec}/bug-regression/.

When your proof is ready, call attach_proof with {finding}, its kind, its files, its command and,
for a rule, the place it must flag. Orbit runs it at {commit} in a fresh checkout holding only its
files, and replies; your task is done once it confirms the proof. If Orbit says nothing runs your
proof's subfolder yet, attach it again with folder_command, the command that runs every proof
in that subfolder, which must fail as your proof does.

If you can't reproduce it, call cannot_prove with {finding} and the reason.
