"""Print the newest permanent data engineering job postings in France and Belgium.

    HYJOBS_API_KEY=... python examples/search.py
"""

import os

from hyjobs import HyJobs

client = HyJobs(api_key=os.environ["HYJOBS_API_KEY"])

for job in client.jobs.iterate(country=["FR", "BE"], q="data engineer", contract_type="permanent", description=False, max_items=20):
    company = (job.get("company") or {}).get("name") or ""
    print(f'{(job.get("posted_at") or "")[:10]}  {job["title"]}  ·  {company}  ·  {job.get("city") or job["country"]}')
