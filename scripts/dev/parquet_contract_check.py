"""
   python scripts/dev/parquet_contract_check.py <production.parquet> > contract_old.txt_summary_
"""
import sys, pyarrow, pyarrow.parquet as pq

t = pq.read_table(sys.argv[1])
df = t.to_pandas()
print("pyarrow", pyarrow.__version__)
print("arrow schema:", t.schema)
print("shape:", df.shape)
print("dtypes:", df.dtypes.to_dict())
