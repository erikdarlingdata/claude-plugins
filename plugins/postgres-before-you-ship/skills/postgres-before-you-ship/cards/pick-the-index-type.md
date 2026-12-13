# Pick the index type

Where it sits in the chart: An index > A new index > "Is a B-tree the right kind?" (GIN, GiST, BRIN, and what each one is for)

A B-tree answers equality, ranges, and sorting on values that sort, and it's the default for good reason. Postgres has other kinds for the questions a B-tree can't answer:

- **GIN** indexes the pieces inside a value: elements of an array, keys in `jsonb`, words in a full-text document, or, with the `pg_trgm` extension, three-letter chunks of text, which makes `LIKE '%middle%'` searchable.
- **GiST** handles ranges, geometry, and anything that can overlap, and powers exclusion constraints: "no two bookings for the same room may overlap."
- **BRIN** summarizes big append-only tables in about a hundred kilobytes, as [Big append-only tables want BRIN](big-append-only-tables-want-brin.md) shows.

## What it costs

Bigger indexes and slower builds than you'd guess. A trigram index on post titles was 143 MB, against 96 to 109 MB for the B-tree on the same column, and took 12 to 13 seconds to build. GIN indexes are also costlier to keep up on every write.

## What it risks

Full-text search answers a different question. `TO_TSVECTOR('english', COALESCE(title, '')) @@ TO_TSQUERY('english', 'postgres')` matched 622 titles, where `ILIKE '%postgres%'` matched 2,098, because full text matches words, and `postgresql` is another word. That's usually what people want from a search box, but it isn't a faster `LIKE`.

Trigrams need three characters: `ILIKE '%sq%'` scanned with the trigram index in place.

## How fast it works

Immediate, for the queries that match. `title ILIKE '%postgres%'` read every entry of the 96 MB B-tree on `title`, 989,000 buffer hits in all, in 630 to 780 ms. With the trigram index, it took about 5.5 ms warm. Full-text search over an expression index took 7 to 11 ms.

## When it backfires

Using a trigger or a check-then-insert to stop overlapping bookings. Both race the same way [upserts](upserts-break-under-concurrency.md) do. An exclusion constraint can't: an overlapping booking for the same room failed with `conflicting key value violates exclusion constraint`, while the same hour in another room, and a booking starting the moment the first ended, both went in.

## Evidence

Demo code and measurements: [evidence/pick-the-index-type.md](../evidence/pick-the-index-type.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Index Types](https://www.postgresql.org/docs/current/indexes-types.html)
- [PostgreSQL documentation: pg_trgm](https://www.postgresql.org/docs/current/pgtrgm.html)
- [PostgreSQL documentation: Exclusion Constraints](https://www.postgresql.org/docs/current/ddl-constraints.html#DDL-CONSTRAINTS-EXCLUSION)
