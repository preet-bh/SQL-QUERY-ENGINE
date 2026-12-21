"""Create data/sales.parquet so you can try Parquet support."""
import pyarrow as pa
import pyarrow.parquet as pq

table = pa.table({
    "sale_id": [1, 2, 3, 4, 5, 6],
    "emp_id": [1, 2, 2, 5, 7, 1],
    "amount": [1200.50, 800.00, 450.25, 3000.00, 150.75, 990.00],
})
pq.write_table(table, "data/sales.parquet")
print("Wrote data/sales.parquet")