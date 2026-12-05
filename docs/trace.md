# Assignment scenario trace

Stock values are on hand / quality held / reserved / available.
Order values are ordered / active reserved / dispatched / cancelled / open unreserved.
A dash means unfulfilled quantity does not apply to the action.

| Event | Stock | O-100 | O-101 | O-102 | Result | Unfulfilled | Replayed | Audit rows |
| --- | --- | --- | --- | --- | --- | ---: | --- | ---: |
| R-01 | 100 / 10 / 80 / 10 | 30 / 30 / 0 / 0 / 0 | 50 / 50 / 0 / 0 / 0 | 25 / 0 / 0 / 0 / 25 | requested 50, reserved 50 | 0 | false | 1 |
| R-02 | 100 / 10 / 90 / 0 | 30 / 30 / 0 / 0 / 0 | 50 / 50 / 0 / 0 / 0 | 25 / 10 / 0 / 0 / 15 | requested 25, reserved 10 | 15 | false | 2 |
| D-01 | 80 / 10 / 70 / 0 | 30 / 30 / 0 / 0 / 0 | 50 / 30 / 20 / 0 / 0 | 25 / 10 / 0 / 0 / 15 | dispatched 20 | — | false | 3 |
| D-01 replay | 80 / 10 / 70 / 0 | 30 / 30 / 0 / 0 / 0 | 50 / 30 / 20 / 0 / 0 | 25 / 10 / 0 / 0 / 15 | dispatched 20 | — | true | 3 |
| C-01 | 80 / 10 / 40 / 30 | 30 / 30 / 0 / 0 / 0 | 50 / 0 / 20 / 30 / 0 | 25 / 10 / 0 / 0 / 15 | cancelled 30, released 30 | — | false | 4 |
| R-03 | 80 / 10 / 55 / 15 | 30 / 30 / 0 / 0 / 0 | 50 / 0 / 20 / 30 / 0 | 25 / 25 / 0 / 0 / 0 | requested 15, reserved 15 | 0 | false | 5 |
