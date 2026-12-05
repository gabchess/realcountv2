import { createServerFn } from "@tanstack/react-start";
import { z } from "zod";
import { requireUser } from "@/lib/auth-middleware";

const TierEnum = z.enum(["likely_bot", "possible_bot", "unlikely_bot"]);
const ActivityEnum = z.enum(["active", "dormant", "never_posted", "unknown"]);
const NetworkEnum = z.enum(["inside", "outside", "unknown"]);

const FollowerInput = z.object({
  username: z.string().min(1).max(100),
  display_name: z.string().max(200).optional(),
  external_id: z.string().max(100).optional(),
  bio: z.string().max(2000).optional(),
  account_created_at: z.string().max(60).optional(),
  followers: z.number().int().min(0).max(1000000000).optional(),
  following: z.number().int().min(0).max(1000000000).optional(),
  posts: z.number().int().min(0).max(1000000000).optional(),
  last_post_at: z.string().max(60).optional(),
  default_avatar: z.boolean().optional(),
  in_network: z.boolean().optional(),
  activity: ActivityEnum,
  network: NetworkEnum,
  band: z.string().max(40),
  tier: TierEnum,
  score: z.number().int().min(0).max(100),
  signals: z.array(z.string().max(40)).max(20),
  source: z.string().max(80).optional(),
});

const ACTIVE = { removed: false };

export const followerStats = createServerFn({ method: "GET" }).middleware([requireUser]).handler(async ({ context }) => {
  const entity = context.getBase44().entities.Follower;
  const [tiers, bands, total] = await Promise.all([
    entity.aggregate({ query: ACTIVE, groupBy: "tier" }),
    entity.aggregate({ query: ACTIVE, groupBy: "band" }),
    entity.count(ACTIVE),
  ]);
  return { tiers: tiers.rows, bands: bands.rows, total };
});

export const listFollowers = createServerFn({ method: "GET" })
  .middleware([requireUser])
  .validator(
    z.object({
      tier: TierEnum.optional(),
      sort: z.enum(["score_desc", "score_asc"]).optional(),
      limit: z.number().int().min(1).max(200).optional(),
      cursor: z.string().max(200).optional(),
    }),
  )
  .handler(async ({ data, context }) => {
    const query = { removed: false };
    if (data.tier) query.tier = data.tier;
    const options = { sort: data.sort === "score_asc" ? "score" : "-score", limit: data.limit ?? 50 };
    if (data.cursor) options.cursor = data.cursor;
    return context.getBase44().entities.Follower.filter(query, options);
  });

export const importFollowers = createServerFn({ method: "POST" })
  .middleware([requireUser])
  .validator(z.object({ accounts: z.array(FollowerInput).min(1).max(2000), source: z.string().max(80).optional() }))
  .handler(async ({ data, context }) => {
    const base44 = context.getBase44();
    await base44.entities.Follower.deleteMany({ created_by_id: context.user.id });
    let imported = 0;
    for (let index = 0; index < data.accounts.length; index += 200) {
      const chunk = data.accounts
        .slice(index, index + 200)
        .map((account) => ({ ...account, source: data.source, removed: false }));
      await base44.entities.Follower.bulkCreate(chunk);
      imported += chunk.length;
    }
    return { imported };
  });

export const markRemoved = createServerFn({ method: "POST" })
  .middleware([requireUser])
  .validator(z.object({ id: z.string().min(1).max(100), removed: z.boolean() }))
  .handler(({ data, context }) => context.getBase44().entities.Follower.update(data.id, { removed: data.removed }));

export const markRemovedMany = createServerFn({ method: "POST" })
  .middleware([requireUser])
  .validator(z.object({ ids: z.array(z.string().min(1).max(100)).min(1).max(500) }))
  .handler(async ({ data, context }) => {
    const result = await context.getBase44().entities.Follower.updateMany({ id: { $in: data.ids } }, { $set: { removed: true } });
    return { updated: result?.updated ?? data.ids.length };
  });

const CLUSTERS = {
  "outside:dormant": "Outside my network, quiet 90+ days",
  "outside:never_posted": "Outside my network, never posted",
};

export const exportSummaryToSheet = createServerFn({ method: "POST" })
  .middleware([requireUser])
  .handler(async ({ context }) => {
    const base44 = context.getBase44();
    const entity = base44.entities.Follower;
    const active = { removed: false };
    const [total, tiers, bands] = await Promise.all([
      entity.count(active),
      entity.aggregate({ query: active, groupBy: "tier" }),
      entity.aggregate({ query: active, groupBy: "band" }),
    ]);
    if (!total) throw new Error("Load your follower list before sending a summary.");
    const likely = tiers.rows.find((row) => row.tier === "likely_bot")?.count ?? 0;

    const flagged = [];
    let cursor;
    for (let page = 0; page < 5; page += 1) {
      const options = { sort: "-score", limit: 200 };
      if (cursor) options.cursor = cursor;
      const result = await entity.filter({ tier: "likely_bot" }, options);
      flagged.push(...result.items);
      if (!result.has_more) break;
      cursor = result.next_cursor;
    }

    const connection = await base44.asServiceRole.connectors.getConnection("googlesheets").catch(() => null);
    if (!connection?.accessToken) throw new Error("Google Sheets is not connected yet.");

    const created = await fetch("https://sheets.googleapis.com/v4/spreadsheets", {
      method: "POST",
      headers: { Authorization: `Bearer ${connection.accessToken}`, "Content-Type": "application/json" },
      body: JSON.stringify({ properties: { title: `RealCount cleanup ${new Date().toISOString().slice(0, 10)}` } }),
    });
    if (!created.ok) throw new Error(`Google Sheets refused the new file (${created.status}).`);
    const sheet = await created.json();

    const rate = total ? `${Math.round((likely * 10000) / total) / 100}%` : "0%";
    const rows = [
      ["RealCount follower cleanup", new Date().toISOString()],
      ["Followers", total],
      ["Estimated bots", likely],
      ["Estimated bot rate", rate],
      ...bands.rows
        .filter((row) => CLUSTERS[row.band])
        .map((row) => [CLUSTERS[row.band], row.count]),
      [],
      ["Handle", "Score", "Activity", "Network", "Signals", "Status"],
      ...flagged.map((item) => [
        `@${item.username}`,
        item.score ?? 0,
        item.activity ?? "",
        item.network ?? "",
        (item.signals ?? []).join(", "),
        item.removed ? "removed" : "flagged",
      ]),
    ];

    const written = await fetch(
      `https://sheets.googleapis.com/v4/spreadsheets/${sheet.spreadsheetId}/values/A1:append?valueInputOption=RAW`,
      {
        method: "POST",
        headers: { Authorization: `Bearer ${connection.accessToken}`, "Content-Type": "application/json" },
        body: JSON.stringify({ values: rows }),
      },
    );
    if (!written.ok) throw new Error(`Google Sheets refused the rows (${written.status}).`);

    return { url: sheet.spreadsheetUrl, rows: flagged.length };
  });