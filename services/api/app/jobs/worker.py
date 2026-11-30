import argparse
import time
from app.config import Settings
from app.ingestion.service import IngestionService
from app.ingestion.removal import RemovalService
from app.retrieval.service import RetrievalService
from app.retrieval.hybrid_service import HybridService


def main():
    args=argparse.ArgumentParser(description="Process queued imports, removals and retrieval snapshots")
    args.add_argument("--once",action="store_true")
    args.add_argument("--snapshots-only",action="store_true",help="Process dense and hybrid snapshots without importing or removing sources")
    options=args.parse_args()
    settings=Settings()
    service=IngestionService(settings)
    retrieval=RetrievalService(settings,tracer=service.tracer)
    hybrid=HybridService(settings,tracer=service.tracer)
    hybrid.store.initialize()
    removals=None if options.snapshots_only else RemovalService(service,index=retrieval.index)
    try:
        while True:
            try:
                did_work=False
                if removals is not None:
                    did_work=removals.process_next()
                    did_work=service.process_next() or did_work
                did_work=retrieval.process_next() or did_work
                did_work=hybrid.process_next() or did_work
            except Exception:
                print("Import worker could not complete a database operation; durable jobs will be retried after recovery.",flush=True)
                did_work=False
            if options.once: break
            if not did_work: time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        service.tracer.close()


if __name__=="__main__": main()
