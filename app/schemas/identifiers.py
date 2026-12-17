# The largest integer a JSON client (an IEEE 754 double) represents exactly.
# It is also far below the INTEGER column limit, so no ID or offset can overflow the database.
MAX_SAFE_INTEGER = 2**53 - 1
