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

export const followerStats = createServerFn({ method: "GET" }).middleware([requireUser]).handler(async ({ context }) => {
  const entity = context.getBase44().entities.Follower;
  const [tiers, bands, total, removed] = await Promise.all([
    entity.aggregate({ groupBy: "tier" }),
    entity.aggregate({ groupBy: "band" }),
    entity.count({}),
    entity.count({ removed: true }),
  ]);
  return { tiers: tiers.rows, bands: bands.rows, total, removed };
});

export const listFollowers = createServerFn({ method: "GET" })
  .middleware([requireUser])
  .validator(
    z.object({
      tier: TierEnum.optional(),
      removed: z.boolean().optional(),
      limit: z.number().int().min(1).max(200).optional(),
      cursor: z.string().max(200).optional(),
    }),
  )
  .handler(async ({ data, context }) => {
    const query = {};
    if (data.tier) query.tier = data.tier;
    if (typeof data.removed === "boolean") query.removed = data.removed;
    const options = { sort: "-score", limit: data.limit ?? 50 };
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