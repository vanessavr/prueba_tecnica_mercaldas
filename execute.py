from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent import root_agent
from app.environment import APP_NAME, SESSION_ID, USER_ID
from app.prompt_generator.callbacks import guardar_reportes


class WorkFlow:
    def __init__(self):
        self.runner: Runner | None = None
        self._session_service: InMemorySessionService | None = None

    async def run(self) -> None:
        print("Iniciando Copiloto Operativo Mercaldas...")
        self._session_service = InMemorySessionService()
        self.runner = await self._create_runner()
        await self._execute_runner()

    async def _create_runner(self) -> Runner:
        await self._session_service.create_session(
            app_name=APP_NAME,
            user_id=USER_ID,
            session_id=SESSION_ID,
        )
        return Runner(
            agent=root_agent,
            app_name=APP_NAME,
            session_service=self._session_service,
        )

    async def _execute_runner(self) -> None:
        user_message = types.Content(
            role="user",
            parts=[types.Part(text="Analiza el inventario de Mercaldas y genera el reporte de alertas operativas.")]
        )

        print("\n[DEBUG] Iniciando runner.run_async...")
        event_count = 0

        async for event in self.runner.run_async(
            user_id=USER_ID,
            session_id=SESSION_ID,
            new_message=user_message,
        ):
            event_count += 1
            author = getattr(event, "author", "?")
            is_final = event.is_final_response() if hasattr(event, "is_final_response") else False
            has_content = bool(event.content) if hasattr(event, "content") else False

            print(f"[DEBUG] Evento #{event_count} | autor={author} | final={is_final} | tiene_content={has_content}")

            if has_content and event.content:
                for part in event.content.parts:
                    if hasattr(part, "text") and part.text:
                        preview = part.text[:200].replace("\n", " ")
                        print(f"         texto preview: {preview}")

        print(f"\n[DEBUG] Runner terminó. Total eventos: {event_count}")

        # ── Ver qué hay en el state ──────────────────────────────────────────
        session = await self._session_service.get_session(
            app_name=APP_NAME,
            user_id=USER_ID,
            session_id=SESSION_ID,
        )

        if session is None:
            print("[ERROR] No se encontró la sesión.")
            return

        state = session.state
        print(f"\n[DEBUG] Claves en state: {list(state.keys()) if hasattr(state, 'keys') else 'N/A'}")

        reporte = state.get("reporte_copiloto", "")
        print(f"[DEBUG] reporte_copiloto: tipo={type(reporte).__name__}, longitud={len(str(reporte)) if reporte else 0} chars")
        if reporte:
            preview = str(reporte)[:300].replace("\n", " ")
            print(f"[DEBUG] reporte_copiloto preview: {preview}")

        print(f"[DEBUG] alertas_quiebre_json presente: {'alertas_quiebre_json' in state}")
        print(f"[DEBUG] fecha_analisis: {state.get('fecha_analisis', 'NO ENCONTRADA')}")

        # ── Guardar Excel + PDF ──────────────────────────────────────────────
        print("\nGenerando Excel y PDF...")
        guardar_reportes(state)
