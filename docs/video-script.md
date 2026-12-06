# Archived hackathon demo video script

This 1 minute 55 second script is for the synthetic browser demo at
[`04771e4`](https://github.com/gabchess/realcountv2/tree/04771e4d168696dca2ec447ec750a081daef7684),
not the [current browser app](../README.md#review-followers-in-the-browser). The steps below require that
revision. The closing “Coming soon” line is part of the original script, not a claim about shipping
behavior or a guarantee about reach.

## Before you record

1. Run `npm ci`, then `npm run dev -- --host 127.0.0.1 --port 5182 --strictPort`.
2. Open `http://127.0.0.1:5182` in a 1920 by 1080 browser window at 100% zoom.
3. Wait for the graph to load, then choose **Reset demo** so the practice history is empty.
4. Check that **Overview** shows 2,000 current followers. Stop and reset again if it shows anything else.

## Shots

| Time | Page and action | Voiceover |
| --- | --- | --- |
| 0:00 to 0:12 | **Overview**. Hold on the tier table. | A creator has 2,000 followers. Some of them are bots, and the follower count alone cannot tell you which ones. RealCount loads the followers into a Relate graph and asks it. |
| 0:12 to 0:25 | **Overview**. Point at **80 followers in 3 bot clusters**. | Each follower is a node. Profile details such as the photo, the handle pattern and the creation week are nodes too. 80 followers share two or more of those details with each other, in three clusters. |
| 0:25 to 0:45 | **Network**. Select **Bot cluster 1**. | Here are the clusters as a graph. Every line joins two followers that share at least two kinds of detail: 1,185 pairs in total. The largest cluster has 40 followers and 780 pairs. The green dots are 6 followers the graph protects. |
| 0:45 to 1:05 | **Groups**, **Open largest group**, then **Inspect synthetic-0461**. Scroll to **Protection**. | This follower shares profile details with others in the cluster. It also replied to, reposted and liked the creator's posts, for four interactions in all. Those interactions are relationships in the graph, so the demo leaves this follower out of the removal projection. |
| 1:05 to 1:25 | **Review**. Select `synthetic-0001`, choose **Approve selected for practice**, then **Run practice**. | Removal starts with a person. You approve accounts one at a time and run a practice. The practice records a simulated block and unblock. Real removals stay at 0, and the follow relationships do not change. |
| 1:25 to 1:45 | **Result**. Hold on the before and after figures. | This page projects removing every unprotected account in the clusters, whatever the practice covered: 2,000 followers today and 1,926 after, 74 fewer. Two clusters collapse and 1,170 shared pairs go with them. The 6 protected followers stay. The whole graph runs in this browser tab, on Relate compiled to WebAssembly. |
| 1:45 to 1:55 | **Result**. Hold, then fade out. | Coming soon: RealCount will make these bots and followers silent for over 90 days unfollow you, so your reach grows. |

## What to say if you have more time

- Relate runs in three places: in a Web Worker in the browser, from the Python toolkit in `realcount/`, and
  through the read-only MCP server described in [agent-access.md](agent-access.md).
- The graph judges can inspect is the single file `data/realcount-demo.rl`. The browser loads its export,
  `public/graph-fixture.json`.
- Shared profile details describe similarity. They do not prove who runs an account.
