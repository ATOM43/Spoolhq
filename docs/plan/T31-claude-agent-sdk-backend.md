### T31 · Claude Agent SDK backend

The Claude Agent SDK behind the same interface, for users with an API key. *Depends on: T27 · 2 h*

- Claude Agent SDK adapter for API keys, with the allowlist enforced by a hook; key from the environment or keychain, never a subscription login.
- Passes T27's contract suite.

Done when:

- [ ] The adapter passes the contract suite
- [ ] The API key never appears in argv, logs or files
