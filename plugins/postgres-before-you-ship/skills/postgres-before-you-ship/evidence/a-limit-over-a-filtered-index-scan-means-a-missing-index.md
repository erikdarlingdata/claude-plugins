# A Limit over a filtered index scan means a missing index: evidence

The card: [A Limit over a filtered index scan means a missing index](../cards/a-limit-over-a-filtered-index-scan-means-a-missing-index.md)

On the Stack Overflow 2010 database. Votes have a primary key on `id` and no index on `postid`. The first five votes for two posts: post 4, whose votes go back to the beginning, and post 4000000, whose fifth vote comes after 93% of the table in id order:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid,
    v.creationdate
FROM public.votes AS v
WHERE v.postid = 4
ORDER BY
    v.id
LIMIT 5;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid,
    v.creationdate
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;
```

Both got the same plan: a Limit over a Gather Merge over a Parallel Index Scan on `pk_votes__id`, with `Filter: (postid = ...)`. For post 4, the three processes threw away 1.04 million rows between them before finding five, in 160 to 270 ms. For post 4000000, they threw away all 9.46 million rows, in 0.8 to 2.4 seconds. The fifth match had turned up by then, but Gather Merge can't hand rows up in order until every worker has a later row or has finished, so each worker ran to the end of its share. Run serially, the walk stopped after 8.85 million.

The estimates were the same for both. On **Postgres 19**, that was 18 votes for the post, and a Limit costing 75,338, about a quarter of the 268,615 underneath it, which is the bet written into the costs.

When the index can't go in, take the order away from the primary key:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid,
    v.creationdate
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id + 0
LIMIT 5;
```

The `+ 0` makes the sort key an expression no index provides, so Postgres plans a Parallel Seq Scan, keeps the matching rows, and sorts them: 270 to 410 ms, every time, for every post.

The fix:

```sql
CREATE INDEX
    votes_postid_id
ON public.votes
    (postid, id);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid,
    v.creationdate
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;

DROP INDEX public.votes_postid_id; /*If you're following along*/
```

An Index Scan on `votes_postid_id`, 7 buffers, 0.04 to 0.09 ms. With `id` second in the key, the rows come out already in order, and there's no sort.
