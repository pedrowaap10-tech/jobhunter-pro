from __future__ import annotations

import asyncio
import argparse
import logging

from scheduler.pipeline import executar_pipeline


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description="Executa o pipeline do JobHunter Pro.")
    parser.add_argument(
        "--plataformas",
        default="gupy",
        help="Lista separada por virgula. Ex: gupy,indeed,linkedin",
    )
    parser.add_argument(
        "--persistir",
        action="store_true",
        help="Persiste vagas no banco quando SQLAlchemy e PostgreSQL estiverem configurados.",
    )
    args = parser.parse_args()

    configure_logging()
    plataformas = [p.strip() for p in args.plataformas.split(",") if p.strip()]
    resumo = await executar_pipeline(plataformas=plataformas, persistir=args.persistir)
    print("Resumo da execucao:")
    for chave, valor in resumo.items():
        print(f"- {chave}: {valor}")


if __name__ == "__main__":
    asyncio.run(main())
