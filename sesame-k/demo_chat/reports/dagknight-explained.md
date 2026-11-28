# DAGKnight, explained in five minutes (fictional briefing)

*DAG Weekly Research. Fictional content for a hackathon demo.*

## The one-line version
DAGKnight is a consensus idea for BlockDAGs that adapts to real network delay instead of assuming a fixed worst case.

## Why it matters
- Classic protocols pick a safety margin in advance. Too small and the network is unsafe; too large and it is slow.
- An adaptive protocol measures how fast blocks actually propagate and orders them accordingly, so it can be both safe and fast when the network is healthy.

## Three things to remember
1. It keeps proof-of-work security.
2. It aims to confirm faster when the network is healthy, without manual tuning.
3. It is research: treat timelines and numbers you read online with care.
