# NOT EXISTS says what you mean

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Looking for rows with no match?" (LEFT JOIN ... IS NULL, NOT IN, NOT EXISTS)

To find users with no posts, a lot of code LEFT JOINs to posts and keeps the rows where the post came back NULL. Postgres can turn that into an anti join, the same plan `NOT EXISTS` gets, but before **Postgres 19** it only does that when the column you test for NULL is one of the join columns. Test the primary key instead, and it joins every user to every one of their posts, then throws the matches away.

`NOT EXISTS` asks the question directly. `NOT IN` looks like the same question until the list it checks contains a NULL, and then it returns no rows at all. It's slow, too, unless Postgres expects the whole list to fit in `work_mem` times `hash_mem_multiplier` (8 MB by default) as a hash table. Otherwise it checks each row against the list one entry at a time.

The opposite question works the same way. `EXISTS` returns each user once, where a JOIN returns a row per matching post and needs a `DISTINCT` to undo it.

## What it costs

Nothing. `NOT EXISTS` is about as long as the LEFT JOIN, and it returns the same rows, as long as the column the LEFT JOIN tests with `IS NULL` can't be NULL on its own, the way `p.id` can't here.

## What it risks

A different answer, when the code being replaced is `NOT IN` on a column that allows NULLs. Asking which users never last-edited a post with `NOT IN` returned 0. That's because 2.4 million posts have no editor, and one NULL in the list makes `NOT IN` unknown for every row. `NOT EXISTS` returned the 211,767 users who never edited anything, and so did `NOT IN` once the subquery filtered out the NULLs.

## How fast it works

It depends on the version. On **Postgres 18**, the LEFT JOIN that tested `p.id IS NULL` got a hash join that read every post, in 1.8 to 2.1 seconds. `NOT EXISTS` got an anti join (a join that keeps only the rows with no match) in 580 to 740 ms. **Postgres 19** uses the NOT NULL constraint on `p.id` to make the LEFT JOIN an anti join too, and both ran in 200 to 280 ms.

Replacing `NOT IN` is the bigger win. At the default `work_mem`, it hadn't finished after 5 minutes on either version. `NOT EXISTS` took 1.3 to 1.7 seconds.

## When it backfires

An `OR` inside the subquery. Checking for users who neither own nor last edited a post, with `p.owneruserid = u.id OR p.lasteditoruserid = u.id`, still got an anti join, but a Nested Loop that compared each user against a materialized copy of every post. For 291 users it took 3.1 to 3.9 seconds. For all of them, it hit a 2-minute timeout. Two `NOT EXISTS` checks joined with `AND` each got their own anti join, and covered every user in 1.6 to 1.9 seconds.

And a column you forget to qualify. Written as `WHERE p.owneruserid = id`, the bare `id` binds to the nearest table that has one, which is `posts`. The subquery stops checking the user at all, runs once, finds no post that owns itself, and the query returns all 298,611 users.

## Evidence

Demo code and measurements: [evidence/not-exists-says-what-you-mean.md](../evidence/not-exists-says-what-you-mean.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Subquery Expressions](https://www.postgresql.org/docs/current/functions-subquery.html)
- [PostgreSQL 19 release notes](https://www.postgresql.org/docs/19/release-19.html)
