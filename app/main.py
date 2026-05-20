import argparse
import logging

from app.core.agent import run_agent, test_read_requests_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Agente de autorizacion de cirugias")
    parser.add_argument(
        "--check-notion",
        action="store_true",
        help="Lee una solicitud de Notion para verificar la conexion y el esquema.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )

    if args.check_notion:
        test_read_requests_database()
        return

    run_agent()


if __name__ == "__main__":
    main()
