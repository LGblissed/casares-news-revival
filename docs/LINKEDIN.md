# LinkedIn draft

Around 2021, my friend Andi built Casares News, a small project that brought headlines from our local press in Carlos Casares into one place. It also let readers export those stories as linked data. Revisiting it years later reminded me how much care went into that first version.

We decided to pick it back up together. The new edition keeps the original name and semantic exports, and makes it easier to find a headline, see which outlet published it, and read the original story. Behind the page, a scheduled refresh gives each publisher its own update path so a single outage can leave the rest of the edition usable.

One of the questions I enjoyed most was how little infrastructure a local news index actually needs. We ended up with a small static page, a periodic collection job, and tests for the parts that can quietly go wrong, from duplicate links to dates and interrupted updates.

The local demo brings together a dated edition of real headlines with a link back to each publisher. We’ve tested how the edition recovers when a feed goes down. Verifying live publisher connections and the browser experience comes before a public launch. Thanks, Andi, for building the original and for revisiting it with me.

Casares News — A project revisited, a friendship continued.
