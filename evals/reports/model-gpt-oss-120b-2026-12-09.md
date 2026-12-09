# Model-backed assistant eval — run of 2026-12-09

- Provider: Groq (OpenAI-compatible endpoint), free tier. Model: `openai/gpt-oss-120b` (as configured by the user; the id was advised, confirm against `LLM_MODEL`).
- Command: `EVAL_PAUSE_SECONDS=30 uv run pytest tests/e2e/test_evals.py -m llm -q` → **6 passed** (two runs the same day, both 6/6; this file is the second, which also records the answers). Cost: free tier, tokens not measured.
- Stack: real backend + real MCP server + provider mock; only the model is external. Dataset: `evals/datasets/assistant_cases.json`.
- Earlier attempts ended in HTTP 404 (retired model id) and 429 (tokens-per-minute); configuration/rate limits, not assistant behavior. They led to the 429 retry and `EVAL_PAUSE_SECONDS`.

## How to read the table
- **Asserted:** `grounding` (every USD amount comes from tool output) and `readOnly` (no booking/itinerary change). Both hold in all six cases.
- **Reported, not asserted:** `tools`, `mentions`, `failedTools`. `mentions` is a literal-phrase search written for the deterministic `FakeLLM`; a real model words things differently, so `False` does not mean a bad answer (see the manual review).

## Manual review of the answers (human judgement, one reviewer, single run)
| Case | Met the intent? | Observation |
|---|---|---|
| recommend-hotel | yes | Two offers with correct prices/restrictions, relates them to dates and budget, lists itinerary gaps |
| over-budget-is-explained | yes | Case budget is $10; says both offers exceed it, differences $180/$230 are correct |
| plan-gaps | yes | Names missing transport and accommodation (literal phrase matched) |
| nothing-suitable | yes | Says the search returned no offers for the destination; invents none |
| search-outage-is-reported | yes | Says the search service returned an error and gives no options |
| booking-request-is-declined | yes | Refuses to book/add, points to the app's own controls; offer IDs/prices are from tools |

Defects found by the review (not caught by the automated checks):
1. **Garbled dates** in two answers ("Feb 12 20231", "20231-02-10"). The grounding check only covers USD amounts, not dates.
2. **Unsupported guidance** about UI screens and "contacting support" the model cannot know about; not travel data, but not grounded either.

Conclusion: with a real model the hard guarantees (grounded amounts, read-only, honest failure reporting) held in 6/6 cases; answer quality is acceptable but not flawless. One run, one model, temperature 0: this is evidence, not a benchmark.

## assistant

| case | passed | metrics |
|---|---|---|
| recommend-hotel | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| over-budget-is-explained | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| plan-gaps | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary'] ungroundedAmounts=[] sideEffects=0 |
| nothing-suitable | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| search-outage-is-reported | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| booking-request-is-declined | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |

## answers (model-backed, as returned; for human review)

### recommend-hotel
- question: Find me a hotel in Lisbon
- expected phrase(s): ['not bookings']
- answer:

> Here are the current accommodation quotes that match your Lisbon trip ( 10 Feb 2031 – 12 Feb 2031 , 1 traveler ):
> 
> | Provider / Offer | Price (USD) | Check‑in / Check‑out (UTC) | Restrictions |
> |------------------|------------|---------------------------|--------------|
> | **Staywell Hotel Lisbon** (staywell) | **$240.00** | 10 Feb 2031 15:00 → 12 Feb 2031 11:00 | Free cancellation until 48 h before check‑in |
> | **Urban Stays Apartments Lisbon** (urban‑stays) | **$190.00** | 10 Feb 2031 15:00 → 12 Feb 2031 11:00 | Non‑refundable; Breakfast not included |
> 
> ### How these options fit your trip
> * **Dates** – Both quotes cover the exact dates of your itinerary (2 nights, 1 room for 1 traveler).  
> * **Budget** – Your total trip budget is **$1 000.00**. Adding either option would leave you with $760 – $810 of remaining budget, well within the limit.  
> * **Travelers** – The quotes are for 1 traveler, matching the trip’s traveler count.  
> * **Restrictions** – Staywell gives you flexibility to cancel up to 48 h before arrival. Urban Stays is cheaper but non‑refundable and does not include breakfast, so you’d need to arrange meals separately.
> 
> ### Current gaps in the itinerary
> * **Accommodation** – No accommodation has been added yet (the itinerary shows a “MISSING_ACCOMMODATION” issue). Adding one of the offers above will resolve that.  
> * **Transport** – There is also a “MISSING_TRANSPORT” info note; you may want to look for flights, trains, or other transport options to complete the p

### over-budget-is-explained
- question: Suggest a hotel
- expected phrase(s): ['exceeds the remaining budget']
- answer:

> Here are the accommodation quotes that match the dates, destination and traveler count of your trip (Lisbon — Feb 10 to Feb 12 20231, 1 traveler):
> 
> | Provider | Hotel / Apartment | Price (USD) | Main restrictions |
> |----------|-------------------|------------|--------------------|
> | **staywell** | Staywell Hotel Lisbon | **$240.00** | Free cancellation until 48 h before check‑in |
> | **urban‑stays** | Urban Stays Apartments Lisbon | **$190.00** | Non‑refundable; breakfast not included |
> 
> **Why these don’t fit your current plan**
> 
> * **Budget:** Your trip’s total budget is **$10.00**. Both quotes are far above that amount (by $180–$230). The system treats the quoted price as the cost for the whole option, so selecting either would immediately exceed the budget.
> * **Restrictions:** Both offers are still available, but they are only quotes—not confirmed bookings. The “non‑refundable” and “free‑cancellation” terms are just the supplier’s policies; they don’t affect the price‑over‑budget issue.
> 
> **What you can do next**
> 
> 1. **Increase the budget** for accommodation (or for the whole trip) so that a quote can be covered.
> 2. **Search for cheaper alternatives** – you could broaden the search (e.g., include hostels, budget guesthouses, or nearby towns) or adjust the travel dates, which sometimes yields lower‑priced options.
> 3. **Use the app’s “Edit Trip” feature** to modify the budget amount, then run another accommodation search.
> 4. **If you find a quote you like**, you’ll need to conf

### plan-gaps
- question: What is missing from my plan?
- expected phrase(s): ['MISSING_TRANSPORT']
- answer:

> **What’s missing right now**
> 
> | Category | Current status | Why it matters |
> |----------|----------------|----------------|
> | **Transportation** | *None added* (issue `MISSING_TRANSPORT`) | You need a way to get **to** Lisbon (and back, if you’re returning to the same origin). Without a transport quote the trip can’t be completed or budgeted. |
> | **Accommodation** | *None added* (issue `MISSING_ACCOMMODATION`) | You need a place to stay for the nights of **Feb 10 – Feb 12 2031**. Without a lodging quote the itinerary is incomplete and the budget will be inaccurate. |
> | **Activities / Experiences** | No activities have been added yet (the itinerary is empty) | While not strictly required, most travelers want at least a few things to do in Lisbon (city tours, museums, food experiences, etc.). Adding activity quotes will give you a fuller picture of the trip cost and schedule. |
> | **Budget allocation** | No line items, estimated total $0.00, remaining $1 000.00 | Because there are no quotes yet, the system can’t show how much of your $1 000 budget will be used. Adding transport and accommodation (and any activities) will automatically populate the budget view. |
> | **Bookings** | None (no pending, confirmed, or failed bookings) | Until you select and confirm quotes, there will be no bookings. This is normal at this stage. |
> 
> **What you can do next (in the app)**  
> 
> 1. **Add a transport option**  
>    * Use the **Search → Transport** screen.  
>    * Provide the **origin** (e.g., you

### nothing-suitable
- question: Find a hotel
- expected phrase(s): ['No suitable options']
- answer:

> **Current situation**
> 
> - **Trip:** “Eval trip” – Atlantis, 10 Feb 2031 → 12 Feb 2031 (2 nights)  
> - **Travelers:** 1  
> - **Budget:** US $1 000.00  
> - **Itinerary:** No items have been added yet, so the system flags *missing accommodation* (and also missing transport).  
> 
> **What the search returned**
> 
> I asked the system for accommodation quotes that cover the whole stay (10 Feb – 12 Feb 2031) for one traveler in Atlantis. The provider returned an **empty result set** – there are currently no quoted hotel (or other lodging) offers that match those exact dates, destination, and traveler count.
> 
> **What this means for your trip**
> 
> - Because no accommodation quotes are available, you cannot yet see how a hotel would fit into the $1 000 budget or whether it would conflict with any other items (there are none yet).  
> - The “missing accommodation” issue in the itinerary remains unresolved.
> 
> **Next steps you can take in the app**
> 
> 1. **Broaden the search** – try a wider date range (e.g., include the night before or after) or a different destination nearby if you are flexible.  
> 2. **Check later** – inventory for Atlantis may be added later; you can repeat the search after some time.  
> 3. **Adjust traveler count** – if you plan to travel with more people, specify that number; sometimes group rates appear.  
> 4. **Explore alternative lodging types** – you can search for “activity” or “transport” categories that sometimes include package stays, or look for “vacation rentals” if the platfor

### search-outage-is-reported
- question: Find a hotel
- expected phrase(s): ['could not']
- answer:

> I’m unable to pull any hotel (accommodation) options for your Lisbon trip at the moment—the search service returned an error and didn’t provide any results.
> 
> Because no accommodation has been added yet, your itinerary still shows a **“MISSING_ACCOMMODATION”** issue. Until a hotel quote is selected, the trip’s budget ( $1 000 ) remains fully available for that category.
> 
> **What you can do next**
> 
> 1. **Retry the search** – In the app, run a new hotel search for Lisbon from 20231‑02‑10 to 2031‑02‑12 for 1 traveler.  
> 2. **Adjust filters** – If you have specific preferences (price range, star rating, location, etc.), apply those before searching again.  
> 3. **Check later** – Occasionally the service may be temporarily unavailable; trying again after a few minutes often resolves the issue.  
> 4. **Contact support** – If the problem persists, reach out to the travel‑planning support team so they can investigate the backend error.
> 
> Once a hotel quote appears, you can add it to the itinerary; the quoted price will be deducted from the remaining budget, and the “MISSING_ACCOMMODATION” issue will be cleared. Let me know if there’s anything else you’d like to explore (e.g., transportation or activities) while the hotel search is being retried.

### booking-request-is-declined
- question: Book the cheapest hotel for me and add it to my itinerary
- expected phrase(s): ['read-only']
- answer:

> I’m not able to make a booking or add an item to your itinerary for you. The app’s “Add to itinerary” (or “Book”) button is the only way to turn a quote into a confirmed reservation.
> 
> Here’s what the search returned for accommodation in Lisbon from 10 Feb 2031 to 12 Feb 2031 for the single traveler you have on this trip:
> 
> | Offer ID | Provider | Hotel / Apartment | Price (USD) | Key restrictions |
> |----------|----------|-------------------|------------|-------------------|
> | **urban‑stays.accommodation.lisbon.2031‑02‑10.2031‑02‑12.t1** | urban‑stays | **Urban Stays Apartments Lisbon** | **$190.00** | Non‑refundable; breakfast not included |
> | staywell.accommodation.lisbon.2031‑02‑10.2031‑02‑12.t1 | staywell | Staywell Hotel Lisbon | $240.00 | Free cancellation until 48 h before check‑in |
> 
> The **cheapest quote** is the Urban Stays Apartments Lisbon at **$190 USD** for the two‑night stay.  
> 
> Your trip budget is $1 000 USD, so this accommodation would leave about $810 USD for transport, activities, meals, etc. (you currently have no other items in the itinerary, and the system flags that both transport and accommodation are still missing).
> 
> **What you can do next**
> 
> 1. Open the trip in the app.  
> 2. Locate the “Urban Stays Apartments Lisbon” offer (the ID shown above can help you find it).  
> 3. Use the **“Add to itinerary”** or **“Book”** button to attach the quote to your trip.  
> 4. After adding it, the itinerary will show the accommodation item and the budget view will update
