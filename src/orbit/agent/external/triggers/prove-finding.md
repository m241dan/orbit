Prove finding {finding} of the review of commit {commit}

The {lens} reported this {severity} finding about commit {commit}, which your copy of the
repository is at:

{finding} · {lens} · {severity} · {kind}: {title}

{body}

Reproduce it at that commit. A rule goes first: if a linter the project already has can catch
the bug, put the rule's files in {spec}/lint/, with one example it must flag and one it must
accept. Otherwise, write a test that fails on an assertion, in {spec}/bug-regression/.

If you can't reproduce it, call cannot_prove with {finding} and the reason.
