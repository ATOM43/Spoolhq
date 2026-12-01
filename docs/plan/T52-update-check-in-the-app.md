### T52 · Update check in the app

Tell users about a new version and install it safely. *Depends on: T50 · 1.5 h*

- Check the update feed at launch and every 6 h, from Rust.
- "Update available · v0.2.0" in Home's top bar and Settings → About, with the release notes as plain text.
- **Install and restart**, disabled with a reason while a run is going.
- A setting to turn checks off; a failed check shows only a quiet line in About.
- The feed's `minimum_version` field is read but not enforced in v0.1.0.

Done when:

- [ ] A newer version in the feed shows the notice, and Install and restart updates the app
- [ ] An update never installs while a run is going
- [ ] An update with a bad signature is refused
