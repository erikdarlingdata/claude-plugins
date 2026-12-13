# jsonb is a column, not a schema

Where it sits in the chart: A table > A new table > "Storing it as JSON?" (jsonb for data whose shape varies, and what it can't index)

`jsonb` is a good place for data whose shape varies, like settings, form answers, or payloads from somewhere else. It's a bad place for fields every query filters, sorts, or joins on. Postgres keeps no per-field statistics inside it, so the planner guesses at every filter on a field, and the indexes that work on `jsonb` as a whole help with fewer kinds of query than you'd expect.

A GIN index on the column serves containment, `doc @> '{"location": "Germany"}'`. It doesn't serve `doc->>'location' = 'Germany'`, which reads like the same question, and it can't do ranges. Pull the fields you filter by range or sort on out into real columns, and leave the rest in the document.

## What it costs

A migration to move hot fields into columns, and keeping the two in step if the document stays the source. GIN indexes are also slower to update than B-trees, so a write-heavy table pays for one on every insert.

## What it risks

Estimates. An equality filter on a field was estimated at a fixed share of the table, about 1,500 rows here, whatever the value, because there are no statistics to say otherwise. An expression index on the field fixes that too, since Postgres gathers statistics on indexed expressions.

And the two GIN flavors. `jsonb_path_ops` made a smaller index, 22 MB against 30 MB, and a faster containment search, but it doesn't support the key-exists operators: `doc ? 'vip'` used a `jsonb_ops` index and scanned the table with only `jsonb_path_ops`.

## How fast it works

Immediate, for the queries that match. On 298,611 user documents, containment through GIN took 2.1 to 7.6 ms. The same question asked with `->>` scanned the table, 5,900 buffers, 36 ms. Users with more than 100,000 reputation, as a cast from the document, scanned too, 42 ms. The same filter on a real `reputation` column with a B-tree took 6 buffers and 0.13 ms.

## When it backfires

Using `jsonb` to skip schema decisions. The decisions don't go away: every reader decodes the same fields, nothing checks their types, and a misspelled key just returns NULL. A column with a type and a constraint says what the data is once, for everyone.

## Evidence

Demo code and measurements: [evidence/jsonb-is-a-column-not-a-schema.md](../evidence/jsonb-is-a-column-not-a-schema.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: JSON Types (jsonb Indexing)](https://www.postgresql.org/docs/current/datatype-json.html#JSON-INDEXING)
- [PostgreSQL documentation: GIN Indexes](https://www.postgresql.org/docs/current/gin.html)
