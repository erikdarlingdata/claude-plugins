# Row triggers run once per row

Where it sits in the chart: A query > Closes its transactions > It changes data > "Is there a trigger on the table?" (Writing one, or modifying a table that has one)

Triggers get more hate than almost anything in a database, and a lot of it is developers blaming the hammer for being blunt. In Postgres, a trigger calls a trigger function, and it runs inside the transaction that fired it, so its work and its locks are part of your modification.

Most triggers are written `FOR EACH ROW`, which runs the function once for every row the statement touches, with `OLD` and `NEW` holding that one row. An audit trigger written that way runs one INSERT per changed row. `FOR EACH STATEMENT` runs once, and with `REFERENCING OLD TABLE AS ... NEW TABLE AS ...` (transition tables), it sees every changed row at once and can do its work in one set-based statement.

## What it costs

Every statement against the table now does the trigger's work too, inside the same transaction, and holds locks for longer. A statement trigger with transition tables keeps that to one extra statement per modification.

## What it risks

`UPDATE OF price` only means `price` was in the SET list. In the test, `SET price = price` fired the trigger for a row whose price didn't change. On a row trigger, add `WHEN (OLD.price IS DISTINCT FROM NEW.price)`, and the function doesn't even get called. A statement trigger can't have both a column list and transition tables, so compare the old and new transition tables instead.

And a row trigger that looks fine one row at a time can be the slowest part of a bulk change, because nobody tested it with one.

## How fast it works

Updating 200,000 rows took 0.74 to 0.82 seconds with no trigger. A row trigger writing an audit row made it 1.59 to 1.80 seconds, and a statement trigger writing the same 200,000 audit rows from its transition tables made it 1.11 to 1.25. That's more than double against about half again.

## When it backfires

Statement triggers fire when nothing changed. An INSERT that inserted zero rows fired the `AFTER INSERT` statement trigger anyway, with an empty transition table, and so did a `MERGE` whose `WHEN NOT MATCHED THEN INSERT` clause never ran: a MERGE fires the statement triggers for every action it names. Write the trigger so an empty transition table does nothing.

## Evidence

Demo code and measurements: [evidence/row-triggers-run-once-per-row.md](../evidence/row-triggers-run-once-per-row.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: CREATE TRIGGER (transition tables)](https://www.postgresql.org/docs/current/sql-createtrigger.html)
- [PostgreSQL documentation: Overview of Trigger Behavior](https://www.postgresql.org/docs/current/trigger-definition.html)
