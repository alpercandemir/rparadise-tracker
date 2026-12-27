# Product decisions

Radio Paradise Tracker helps listeners identify a song, discover music across
Main, Mellow and RockIt!, and explore when each mix played it. It is an
independent fan project. Send listeners to Radio Paradise for the broadcast,
lyrics and community discussion. Keep the station credit and the
[third-party content notice](../README.md#license-and-third-party-content).

Use these questions when changing a feature.

- **What did we actually hear?** An observation is the first time the collector
  saw that play. An imported broadcast has a station timestamp. Keep the source
  visible in history. Show stale or missing information honestly, including
  gaps during downtime. Never infer additional plays from elapsed time.
- **What does the number count?** Records keeps each mix separate. Songs combines
  exact artist, title and album matches across mixes. A different album stays
  separate. A new appearance on another mix cannot make an old song a discovery.
  Label a sample such as the latest 500 tracks separately from archive totals.
- **Can the listener get back here?** Preserve search, filters, order and page in
  the address. Opening details from Songs retains combined statistics. Opening
  a shared song address shows its own mix. Show dates and apply history filters
  in the same browser timezone.
- **What does the lookup cost?** Let people browse without fetching details for
  every row. Refresh the affected mix when it changes. If a provider cannot
  identify a recording confidently, keep the listening history and offer a
  search instead of attributing the wrong performance.

For exact behavior see [Explore the app](../README.md#explore-the-app),
[query and time semantics](records-api.md) and the [frontend guide](../frontend/README.md).
