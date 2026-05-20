import argparse
import logging
import os

from app.core.agent import run_agent, test_read_requests_database
from app.form_server import run_form_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Agente de autorizacion de cirugias")
    parser.add_argument(
        "--check-notion",
        action="store_true",
        help="Lee una solicitud de Notion para verificar la conexion y el esquema.",
    )
    parser.add_argument(
        "--form",
        action="store_true",
        help="Levanta un formulario web local para crear solicitudes.",
    )
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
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

    if args.form:
        run_form_server(args.host, args.port)
        return

    run_agent()


if __name__ == "__main__":
    main()
