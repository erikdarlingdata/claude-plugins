# Normalize until it hurts, then measure

Where it sits in the chart: A table > A new table > "One wide table or several narrow ones?" (When denormalizing is honest vs lazy)

Wide tables are convenient to write and expensive to read: pages hold whole rows, so every column stored in the row means fewer rows per page, and a scan of the table reads every one of those pages no matter which columns the query asked for.

And half the normalization picture is repeating groups: phone1, phone2, email1, email2 is a table wearing a column costume. So is a list packed into one string, like the Stack Overflow `tags` column, `<sql><postgresql><indexing>`. EAV (entity, attribute, value: one row per attribute instead of one column per attribute) gets a deservedly bad rap as a general design. But for a small, closed set of attributes that all share one shape, like phone numbers and email addresses, it's exactly the right answer.

Denormalizing is fine when it's measured: you profiled the joins, they hurt, and you accepted the duplication. The lazy version is ninety columns because migrations are annoying.

## What it costs

More tables and more joins. Each join is cheap when the columns it joins on are indexed, but the bill comes from the ones that aren't.

## What it risks

Splitting tables without indexing the columns that join them back together. A normalized design with unindexed foreign key columns pays for every join with a scan, and every delete of a parent row with one too, as [Constraints help the planner](constraints-help-the-optimizer.md) showed.

## How fast it works

Finding the 3,430 posts tagged `postgresql` with `LIKE '%<postgresql>%'` read every entry of the 53 MB index on `tags`, 676,000 buffer hits in all, in 190 to 760 ms. A `post_tags` table with one row per post and tag counted them in 17 buffers and about 0.5 ms. The next tag becomes an INSERT instead of a string edit.

## When it backfires

The narrow table isn't free. Every row in Postgres carries a header of about 24 bytes, so a table of two integers is mostly header, and it needs an index in each direction. It also backfires when the app still wants the wide row and pivots the pieces back together on a hot path.

## Evidence

Demo code and measurements: [evidence/normalize-until-it-hurts-then-measure.md](../evidence/normalize-until-it-hurts-then-measure.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Arrays](https://www.postgresql.org/docs/current/arrays.html)
- [PostgreSQL documentation: GIN Indexes](https://www.postgresql.org/docs/current/gin.html)
