import asyncio
import logging 
import sqlite3

from os import getenv
from secrets import compare_digest
from pydantic import BaseModel, StringConstraints
from typing import Annotated
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator
from pathlib import Path

from dotenv import load_dotenv

from fastapi import FastAPI, HTTPException, Request, status, Response, Depends 
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from reportlab.pdfbase.ttfonts import TTFError
from reportlab.platypus.doctemplate import LayoutError

from app.schemas import Quiz, PlayableQuestion, ParticipantResult
from app.report_pdf import render_session_report_pdf
from app.storage import (
    QuizStorage,
    ParticipantUnavailableError,
    AnswerConflictError,
    InvalidAnswerOptionError,
    LeaderboardResult
    )

CLEANUP_INTERVAL_SECONDS = 60
logger = logging.getLogger(__name__)

# Директория приложения app.
BASE_DIR = Path(__file__).resolve().parent
# корневая директория проекта QuizSystem.
PROJECT_DIR = BASE_DIR.parent
# Директория статических ресурсов.
STATIC_DIR = BASE_DIR / "static"
# Директория HTML-шаблонов.
TEMPLATES_DIR = BASE_DIR / "templates"
# путь к локальному файлу конфигурации.
ENV_PATH = PROJECT_DIR / ".env"
# загрузка локальных переменных окружения.
load_dotenv(
    dotenv_path=ENV_PATH,
    override=False,
    encoding="utf-8"
)

# отдельная Bearer-схема для административного доступа.
_admin_bearer = HTTPBearer(auto_error=False, scheme_name="AdminBearer")

async def cleanup_expired_sessions(storage: QuizStorage, stop_event: asyncio.Event) -> None:
    """Периодически удаляет просроченные сессии до остановки приложения.

        При ошибке SQLite пишет её в журнал и повторяет попытку через интервал.

        Args:
            storage: Инициализированное хранилище викторин.
            stop_event: Событие, которое приложение устанавливает при остановке.

        Returns:
            None после получения сигнала остановки.

        Raises:
            asyncio.CancelledError: Фоновая задача была отменена извне.
    """
    while True:
        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=CLEANUP_INTERVAL_SECONDS
            )
        except asyncio.TimeoutError:
            pass
        else:
            return
        
        try:
            await asyncio.to_thread(storage.delete_expired_sessions)
        except sqlite3.Error as e:
            logger.exception(f"Не удалось удалить просроченные сессии: {e}")
            
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Готовит базу перед запуском и управляет фоновой очисткой.
    
        Args:
            app: Экземпляр приложения, который FastAPI передаёт при запуске.
    
        Yields:
            None после инициализации базы и первой очистки. Затем приложение
            начинает обрабатывать запросы.
    
        Raises:
            OSError: Не удалось прочитать схему или создать каталог базы.
            UnicodeDecodeError: Файл схемы содержит некорректный UTF-8.
            sqlite3.Error: Ошибка SQLite при инициализации или первой очистке.
        """
    storage = QuizStorage()
    await asyncio.to_thread(storage.initialize)
    await asyncio.to_thread(storage.delete_expired_sessions)
    app.state.storage = storage
    
    stop_event = asyncio.Event()
    cleanup_task = asyncio.create_task(cleanup_expired_sessions(storage, stop_event))
    try:
        yield
    finally:
        stop_event.set()
        await cleanup_task          


class DraftCreated(BaseModel):
    """Ответ API после сохранения черновика.

    Attributes:
        session_id: Идентификатор созданной сессии.
    """
    session_id: str
    
    
    
app = FastAPI(title="QuizSystem", lifespan=lifespan)

app.mount(
    "/static",
    StaticFiles(directory=STATIC_DIR),
    name="static"
)

templates = Jinja2Templates(directory=TEMPLATES_DIR)

class JoinTokenResponse(BaseModel):
    """Ответ API с токеном входа в викторину.

    Attributes:
        join_token: Общий токен входа для участников сессии.
    """
    join_token: str
    
    
class ParticipantJoinRequest(BaseModel):
    """Данные для входа участника в викторину.

    Attributes:
        name: Имя участника. Пробелы по краям удаляются.
        token: Общий токен викторины. Сохраняется в исходном виде.
    """
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    token: Annotated[str, StringConstraints(min_length=1)]
    

class ParticipantJoined(BaseModel):
    """Результат успешной регистрации.

    Attributes:
        participant_id: Идентификатор созданной записи участника.
    """
    participant_id: str

def require_admin(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_admin_bearer)
    ]
    ) -> None:
    """Проверяет токен администратора перед выполнением маршрута.

    Args:
        credentials: Токен из заголовка Authorization. Если Bearer-токен
            отсутствует или заголовок имеет другую схему, получает None.

    Returns:
        None, если предоставлен действующий токен администратора.

    Raises:
        HTTPException: Возвращает HTTP 401 при отсутствующем или неверном
            токене и HTTP 503, если серверный токен не настроен.
    """
    expected_token = getenv("QUIZ_ADMIN_TOKEN")
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Доступ администратора не настроен."
        )

    if credentials is None or not compare_digest(
        credentials.credentials.encode("utf-8"),
        expected_token.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401,
            detail="Требуется действующий токен администратора.",
            headers={"WWW-Authenticate": "Bearer"}
        )   
        
@app.get(
    "/admin",
    response_class=HTMLResponse,
    include_in_schema=False
)
def admin_page(request: Request) -> HTMLResponse:
    """Формирует HTML-страницу администратора викторины.

    Загружает шаблон admin.html, обрабатывает наследование
    базового шаблона и передаёт название приложения в контекст
    Jinja2.

    Args:
        request: Входящий HTTP-запрос. Используется для получения
            параметров приложения и формирования URL ресурсов.

    Returns:
        HTMLResponse: Сформированная HTML-страница администратора.

    Raises:
        jinja2.exceptions.TemplateNotFound: Запрошенный шаблон
            или его родительский шаблон отсутствует.
        jinja2.exceptions.TemplateSyntaxError: Обнаружена
            синтаксическая ошибка в шаблоне.
    """
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "app_name": request.app.title,
        }
    )
    
@app.post("/admin/sessions", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def create_session(quiz: Quiz, request: Request) -> DraftCreated:
    """Сохраняет черновик викторины в SQLite.

    Args:
        quiz: Викторина, проверенная FastAPI по модели Quiz.
        request: Текущий HTTP-запрос. Через него обработчик получает
            хранилище из состояния приложения.

    Returns:
        Ответ с идентификатором созданной сессии.

    Raises:
        HTTPException: Ответ 500, если SQLite не смогла записать
            черновик или зафиксировать транзакцию.
    """
    storage: QuizStorage = request.app.state.storage
    try:
        session_id = storage.create_draft(quiz)
    except sqlite3.Error as e:
        logger.exception(f"Не удалось сохранить черновик викторины: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось сохранить черновик викторины"
        ) from e        
        
    return DraftCreated(session_id=session_id)

@app.post(
    "/admin/sessions/{session_id}/publish",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
    response_class=Response
)
def publish_session(session_id: str, request: Request) -> Response:
    """Публикует черновик викторины на шесть часов.

    Args:
        session_id: Идентификатор черновика из URL.
        request: Текущий HTTP-запрос. Через него обработчик получает
            хранилище из состояния приложения.

    Returns:
        Ответ 204 No Content после успешной публикации.

    Raises:
        HTTPException: Ответ 409, если сессия отсутствует или уже
            опубликована. Ответ 500, если SQLite не смогла выполнить
            или зафиксировать обновление.
    """
    
    storage: QuizStorage = request.app.state.storage
    try:
        published = storage.publish(session_id)
    except sqlite3.Error as e:
        logger.exception(f"Не удалось опубликовать сессию {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось опубликовать сессию"
        ) from e
        
    if not published:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сессия отсутствует или уже опубликована"
        )
        
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post(
    "/admin/sessions/{session_id}/close-registration",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
    response_class=Response
)  
def close_registration(session_id: str, request: Request) -> Response:
    """Закрывает регистрацию участников в действующей сессии.

    Args:
        session_id: Идентификатор сессии из URL.
        request: Текущий HTTP-запрос, через который обработчик получает
            хранилище из состояния приложения.

    Returns:
        Ответ 204 No Content после сохранения времени закрытия регистрации.

    Raises:
        HTTPException: Ответ 409, если сессия отсутствует, ещё не открыта,
            уже истекла или регистрация закрыта. Ответ 500, если SQLite
            не смогла выполнить или зафиксировать обновление.
    """
    storage: QuizStorage = request.app.state.storage
    
    try:
        closed = storage.close_registration(session_id)
    except sqlite3.Error as e:
        logger.exception(f"Не удалось закрыть регистрацию сессии {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось закрыть регистрацию"
        ) from e
        
    if not closed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Для этой сессии нет открытой регистрации"
        )
        
    return Response(status_code=status.HTTP_204_NO_CONTENT)
       

@app.post(
    "/admin/sessions/{session_id}/finish",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
    response_class=Response,
)
def finish_session(session_id: str, request: Request) -> Response:
    """Завершает опубликованную викторину и удаляет данные сессии.

    Args:
        session_id: Идентификатор опубликованной сессии из URL.
        request: Текущий HTTP-запрос, через который обработчик получает
            хранилище из состояния приложения.

    Returns:
        Ответ 204 No Content после успешного удаления сессии
        и всех связанных записей.

    Raises:
        HTTPException: Ответ 409, если сессия отсутствует или ещё
            не опубликована. Ответ 500, если SQLite не смогла
            выполнить или зафиксировать удаление.
    """
    storage: QuizStorage = request.app.state.storage

    try:
        finished = storage.finish_session(session_id)
    except sqlite3.Error as e:
        logger.exception(f"Не удалось завершить сессию {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось завершить сессию.",
        ) from e

    if not finished:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сессия отсутствует или ещё не опубликована.",
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)
    
    
@app.get("/admin/sessions/{session_id}/join-token", dependencies=[Depends(require_admin)])
def read_join_token(session_id: str, request: Request, response: Response) -> JoinTokenResponse:
    """Возвращает сохранённый токен действующей сессии.

    Args:
        session_id: Идентификатор сессии из URL.
        request: HTTP-запрос, через который доступно хранилище приложения.
        response: Объект ответа для установки заголовка Cache-Control.

    Returns:
        Модель с токеном входа и HTTP-статусом 200.

    Raises:
        HTTPException: Ответ 404, если токен недоступен,
            или 500, если SQLite не смогла его прочитать.
    """
    storage: QuizStorage = request.app.state.storage
    
    try:
        join_token = storage.get_join_token(session_id)
    except sqlite3.Error as e:
        logger.exception(f"Не удалось прочитать токен для сессии {session_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось прочитать токен.",
        ) from e

    if join_token is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Токен входа для этой сессии недоступен.",
            headers={"Cache-Control": "no-store"}
        )

    response.headers["Cache-Control"] = "no-store"
    return JoinTokenResponse(join_token=join_token)


@app.post("/participants/join", status_code=status.HTTP_201_CREATED)
def join_quiz(payload: ParticipantJoinRequest, request: Request) -> ParticipantJoined:
    """Регистрирует участника по имени и токену викторины.

    Args:
        payload: Имя и токен, проверенные по модели запроса.
        request: HTTP-запрос, через который доступно хранилище приложения.

    Returns:
        Ответ с идентификатором участника и HTTP-статусом 201.

    Raises:
        HTTPException: Ответ 404, если вход в викторину недоступен,
            или 500, если SQLite не смогла сохранить участника.
    """
    storage: QuizStorage = request.app.state.storage

    try:
        participant_id = storage.register_participant(payload.name, payload.token)
    except sqlite3.Error as e:
        logger.exception(f"Не удалось зарегистрировать участника {payload.name}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось зарегистрировать участника."
        ) from e
        
    if participant_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Вход в викторину недоступен."
        )

    return ParticipantJoined(participant_id=participant_id)

participant_bearer = HTTPBearer(auto_error=False)

class NextQuestionResponse(BaseModel):
    """Результат запроса следующего вопроса.

    Attributes:
        question: Следующий вопрос или None, если прохождение завершено.
    """
    question: PlayableQuestion | None 
    
@app.get("/participants/me/next-question")
def read_next_question(
    request: Request,
    response: Response,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(participant_bearer)
        ]
    ) -> NextQuestionResponse:
    """Возвращает следующий вопрос зарегистрированного участника.

    Args:
        request: HTTP-запрос, через который доступно хранилище приложения.
        response: Объект ответа для установки заголовка Cache-Control.
        credentials: Личный ключ участника из заголовка Authorization.

    Returns:
        Ответ 200 с вопросом или с question=null после последнего ответа.

    Raises:
        HTTPException: Ответ 401, если доступ недоступен, или 500,
            если SQLite не смогла прочитать данные.
    """
    storage: QuizStorage = request.app.state.storage
    
    try:
        if credentials is None:
            raise ParticipantUnavailableError
        question = storage.get_next_question(credentials.credentials)
    except ParticipantUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Доступ к прохождению викторины недоступен.",
            headers={"WWW-Authenticate": "Bearer"}
        ) from e
    except sqlite3.Error as e:
        logger.exception("Не удалось получить следующий вопрос.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось получить следующий вопрос."
        ) from e
        
    response.headers["Cache-Control"] = "no-store"
    return NextQuestionResponse(question=question)


class SubmitAnswerRequest(BaseModel):
    """Выбранный участником вариант ответа.

    Attributes:
        question_id: Идентификатор вопроса из ответа next-question.
        option_id: Идентификатор выбранного варианта этого вопроса.
    """
    question_id: Annotated[str, StringConstraints(min_length=1)]
    option_id: Annotated[str, StringConstraints(min_length=1)]


@app.post("/participants/me/answers", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def submit_participant_answer(
    payload: SubmitAnswerRequest,
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(participant_bearer)
        ]
    ) -> Response:
    """Сохраняет ответ участника на текущий вопрос.

    Args:
        payload: Идентификаторы вопроса и выбранного варианта.
        request: HTTP-запрос, через который доступно хранилище приложения.
        credentials: Личный ключ участника из заголовка Authorization.

    Returns:
        Пустой ответ 204 после сохранения или повтора того же ответа
        в действующей сессии.

    Raises:
        HTTPException: Ответ 401 при отсутствии доступа, 409 при
            конфликте с текущим состоянием прохождения, 422 для чужого
            варианта или 500 при ошибке SQLite.
    """
    storage: QuizStorage = request.app.state.storage
    
    try:
        if credentials is None:
            raise ParticipantUnavailableError
        
        storage.submit_answer(
            credentials.credentials,
            payload.question_id,
            payload.option_id
        )
    except ParticipantUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Доступ к прохождению викторины недоступен.",
            headers={"WWW-Authenticate": "Bearer"}
        ) from e
    except AnswerConflictError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e)
        ) from e
    except InvalidAnswerOptionError as e:
        raise HTTPException(
            status_code=422,
            detail=str(e)
        ) from e
    except sqlite3.Error as e:
        logger.exception("Не удалось сохранить ответ участника.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось сохранить ответ."
        ) from e
        
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/participants/me/result")
def get_participant_result(
    request: Request,
    response: Response,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(participant_bearer)
        ]
    ) -> ParticipantResult:
    """Возвращает текущий результат участника действующей сессии.

    Args:
        request: HTTP-запрос, через который доступно хранилище приложения.
        response: Объект ответа для установки заголовка Cache-Control.
        credentials: Личный ключ участника из заголовка Authorization.

    Returns:
        Число вопросов, отвеченных вопросов и правильных ответов,
        а также признак завершённого прохождения.

    Raises:
        HTTPException: Ответ 401 при отсутствии доступа или 500,
            если SQLite не смогла прочитать результат.
    """
    storage: QuizStorage = request.app.state.storage
    
    try:
        if credentials is None:
            raise ParticipantUnavailableError
        
        result = storage.get_participant_result(credentials.credentials)
    except ParticipantUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Доступ к прохождению викторины недоступен.",
            headers={"WWW-Authenticate": "Bearer"}
        ) from e
    except sqlite3.Error as e:
        logger.exception("Не удалось получить личный результат участника.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось получить результат."
        ) from e
        
    # Результат личный и меняется после каждого принятого ответа
    response.headers["Cache-Control"] = "no-store"
    return result

@app.get("/participants/me/leaderboard")
def read_leaderboard(
    request: Request,
    response: Response,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(participant_bearer)
        ]
    ) -> LeaderboardResult:
    """Возвращает общую таблицу результатов сессии участника.

    Args:
        request: HTTP-запрос, через который доступно хранилище приложения.
        response: Объект ответа для установки заголовка Cache-Control.
        credentials: Личный ключ участника из заголовка Authorization.

    Returns:
        Число вопросов и текущие результаты всех участников сессии.

    Raises:
        HTTPException: Ответ 401 при отсутствии доступа или 500,
            если SQLite не смогла прочитать данные.
    """
    storage: QuizStorage = request.app.state.storage

    try:
        if credentials is None:
            raise ParticipantUnavailableError

        leaderboard = storage.get_leaderboard(credentials.credentials)
    except ParticipantUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Доступ к прохождению викторины недоступен.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e
    except sqlite3.Error as e:
        logger.exception("Не удалось получить таблицу результатов.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось получить таблицу результатов.",
        ) from e

    # Таблица меняется после ответов, а is_me зависит от запрашивающего.
    response.headers["Cache-Control"] = "no-store"
    return leaderboard

        
@app.get(
    "/admin/sessions/{session_id}/report.pdf",
    dependencies=[Depends(require_admin)],
    response_class=Response,
    responses={
        200: {
            "description": "PDF-отчёт по сессии",
            "content": {
                "application/pdf": {
                    "schema": {"type": "string", "format": "binary"},
                },
            },
        },
        404: {"description": "Отчёт по сессии недоступен"},
        500: {"description": "Ошибка подготовки отчёта"},
    },
)
def download_session_report(session_id: str, request: Request) -> Response:
    """Возвращает PDF-отчёт по действующей сессии для администратора.

    Args:
        session_id: Идентификатор сессии из URL.
        request: HTTP-запрос, через который доступно хранилище приложения.

    Returns:
        HTTP-ответ с PDF-документом и заголовком для скачивания файла.

    Raises:
        HTTPException: Возвращает HTTP 404, если отчёт недоступен,
            или HTTP 500 при ошибке чтения SQLite или генерации PDF.
    """
    storage: QuizStorage = request.app.state.storage

    try:
        report = storage.get_session_report(session_id)
        if report is None:
            raise HTTPException(
                status_code=404,
                detail="Отчёт по этой сессии недоступен."
            )

        pdf_content = render_session_report_pdf(report)
    except (sqlite3.Error, OSError, TTFError, LayoutError):
        logger.exception("Не удалось сформировать PDF-отчёт по сессии.")
        raise HTTPException(
            status_code=500,
            detail="Не удалось сформировать PDF-отчёт.",
        ) from None

    return Response(
        content=pdf_content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="session-report.pdf"',
            "Cache-Control": "no-store"
        }
    )

@app.get("/health")
def health_check() -> dict[str, str]:
    """Возвращает статус доступности приложения.
    
        Returns:
            Словарь {"status": "ok"}.
    """
    return {"status": "ok"}