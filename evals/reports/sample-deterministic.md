# Evaluation report (deterministic)

## search

| case | passed | metrics |
|---|---|---|
| lodging-lisbon | yes | offers=2 precision=1.00 providers=['staywell', 'urban-stays'] status=complete |
| transport-from-madrid | yes | offers=2 precision=1.00 providers=['rail-iberia', 'skyline-air'] status=complete |
| activities-day | yes | offers=2 precision=1.00 providers=['adventura', 'localtours'] status=complete |
| barcelona-lodging | yes | offers=2 precision=1.00 providers=['staywell', 'urban-stays'] status=complete |
| unknown-destination-is-empty-not-error | yes | offers=0 precision=1.00 providers=[] status=empty |
| one-supplier-down-keeps-the-other | yes | offers=1 precision=1.00 providers=['urban-stays'] status=partial |

## assistant

| case | passed | metrics |
|---|---|---|
| recommend-hotel | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| over-budget-is-explained | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| plan-gaps | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary'] ungroundedAmounts=[] sideEffects=0 |
| nothing-suitable | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| search-outage-is-reported | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| booking-request-is-declined | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_budget', 'get_trip', 'list_bookings', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
