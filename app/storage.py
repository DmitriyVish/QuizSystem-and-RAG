"""Хранение викторин и состояний сессий в SQLite."""

import logging
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4
from secrets import token_urlsafe
from datetime import UTC, datetime

from app.schemas import (
    AnswerOption,
    Question,
    Quiz,
    PlayableQuestion,
    ParticipantResult,
    LeaderboardEntry,
    LeaderboardResult,
    SessionReport,
    SessionReportAnswer,
    SessionReportParticipant
    )

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "quizsystem.sqlite3"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SESSION_TTL_SECONDS = 6 * 60 * 60

class ParticipantUnavailableError(LookupError):
    """Участник не найден или его сессия больше недоступна."""
    
class AnswerConflictError(ValueError):
    """Вопрос сейчас недоступен или ответ на него уже сохранён."""
    
class InvalidAnswerOptionError(ValueError):
    """Вариант ответа не найден у текущего вопроса."""


class QuizStorage:
    """Хранит викторины и управляет публикацией и закрытием регистрации.

    Каждая операция использует отдельное подключение к файловой базе SQLite.
    Перед первым чтением или записью нужно вызвать initialize().
    """

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        """Запоминает путь к базе для последующих операций.

        Args:
            db_path: Путь к файлу SQLite. По умолчанию используется
                data/quizsystem.sqlite3 в корне проекта.
        """
        self._db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        """Открывает соединение с ручным запуском транзакций.

        Для соединения включает проверку внешних ключей и доступ к столбцам
        результата по имени через sqlite3.Row. Соединение закрывает вызывающий код.

        Returns:
            Настроенное открытое соединение SQLite.

        Raises:
            sqlite3.Error: Не удалось открыть или настроить соединение.
        """
        # Управляем транзакциями явно, начиная с SQL-команды BEGIN.
        connection = sqlite3.connect(self._db_path, isolation_level=None)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.row_factory = sqlite3.Row
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    @contextmanager
    def _transaction(self, *, immediate: bool = False) -> Generator[sqlite3.Connection, None, None]:
        """Открывает транзакцию на время выполнения блока with.

        При успешном выходе фиксирует изменения. При исключении
        откатывает транзакцию. Соединение закрывается в обоих случаях.

        Args:
            immediate: При True начинает транзакцию записи до первого
                запроса. При False использует обычный BEGIN.

        Yields:
            Соединение SQLite с открытой транзакцией.

        Raises:
            sqlite3.Error: Не удалось открыть соединение, начать,
                зафиксировать или откатить транзакцию.
        """
        # Контекст sqlite3.Connection откатывает изменения при исключении.
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            
    def initialize(self) -> None:
        """Создаёт каталог базы и применяет schema.sql в одной транзакции.

        Повторный вызов сохраняет существующие таблицы и данные.

        Returns:
            None.

        Raises:
            OSError: Не удалось прочитать schema.sql или создать каталог базы.
            UnicodeDecodeError: Файл схемы содержит некорректный UTF-8.
            sqlite3.Error: Не удалось открыть базу, применить или зафиксировать схему.
        """
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        with closing(self._connect()) as connection, connection:
            # BEGIN находится внутри скрипта, поскольку executescript()
            # может зафиксировать уже открытую транзакцию перед исполнением.
            connection.executescript(f"BEGIN IMMEDIATE;\n{schema}")
            self._migrate_join_tokens(connection)

        logger.info("Схема базы викторин готова.")
        
    @staticmethod
    def _migrate_join_tokens(connection: sqlite3.Connection) -> None:
        """Добавляет поле токена и заполняет его для действующих сессий.

        Args:
            connection: Соединение SQLite с открытой транзакцией записи
                и sqlite3.Row в качестве row_factory.

        Returns:
            None.

        Raises:
            sqlite3.Error: Не удалось обновить схему или назначить токены.
        """
        columns = connection.execute("PRAGMA table_info(quiz_sessions)").fetchall()
        if not any(column["name"] == "join_token" for column in columns):
            connection.execute("ALTER TABLE quiz_sessions ADD COLUMN join_token TEXT")
            
        # Создаём индекс после проверки столбца, чтобы обновить и старую базу
        connection.execute(
            f"""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_quiz_sessions_join_token
                ON quiz_sessions (join_token)
            """            
        )
        
        sessions = connection.execute(
            f"""
                SELECT id
                FROM quiz_sessions
                WHERE join_token IS NULL
                    AND published_at <= unixepoch("now")
                    AND expires_at > unixepoch("now")
            """            
        ).fetchall()
        
        connection.executemany(
            f"""
                UPDATE quiz_sessions
                SET join_token = ?
                WHERE id = ?
            """,
            ((token_urlsafe(16), session["id"]) for session in sessions)
        )
        
        

    def create_draft(self, quiz: Quiz) -> str:
        """Сохраняет черновик, вопросы и варианты ответов в одной транзакции.

        Позиции вопросов и вариантов отсчитываются с нуля и сохраняют
        порядок из переданной викторины.

        Args:
            quiz: Проверенная модель Quiz с заголовком, версией схемы,
                вопросами, вариантами ответов и ID правильных вариантов.

        Returns:
            ID новой сессии в виде 32 шестнадцатеричных символов.

        Raises:
            sqlite3.IntegrityError: Данные нарушают ограничения схемы,
                например правильный вариант отсутствует у своего вопроса.
            sqlite3.Error: Другая ошибка SQLite при записи или фиксации.
        """
        session_id = uuid4().hex

        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO quiz_sessions (id, schema_version, title) VALUES (?, ?, ?)",
                (session_id, quiz.schema_version, quiz.title),
            )
            for question_position, question in enumerate(quiz.questions):
                connection.execute(
                    """
                    INSERT INTO questions (session_id, id, position, text, correct_option_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        session_id, question.id, question_position,
                        question.text, question.correct_option_id,
                    ),
                )
                connection.executemany(
                    """
                    INSERT INTO answer_options (session_id, question_id, id, position, text)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        (session_id, question.id, option.id, position, option.text)
                        for position, option in enumerate(question.options)
                    ),
                )

        logger.info(
            "Черновик сохранён. session_id=%s, вопросов=%d.",
            session_id, len(quiz.questions),
        )
        return session_id
    
    def load_quiz(self, session_id: str) -> Quiz | None:
        """Загружает полную викторину для администратора.

        Сохраняет порядок вопросов и вариантов и включает ID правильных ответов.
        Читает данные одним согласованным снимком. При восстановлении
        моделей ошибки их валидации передаются вызывающему коду.

        Args:
            session_id: ID сессии, возвращённый create_draft().

        Returns:
            Модель Quiz, если запись сессии есть в базе, или None, если её нет.
            Поиск выполняется по ID независимо от статуса публикации и срока.

        Raises:
            sqlite3.Error: Не удалось выполнить чтение из базы.
        """
        # Все SELECT внутри транзакции читают согласованный снимок базы.
        with self._transaction() as connection:
            session = connection.execute(
                "SELECT schema_version, title FROM quiz_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if session is None:
                return None

            option_rows = connection.execute(
                """
                SELECT question_id, id, text
                FROM answer_options
                WHERE session_id = ?
                ORDER BY question_id, position
                """,
                (session_id,),
            )
            options_by_question: dict[str, list[AnswerOption]] = {}
            for row in option_rows:
                option = AnswerOption(id=row["id"], text=row["text"])
                options_by_question.setdefault(row["question_id"], []).append(option)

            question_rows = connection.execute(
                """
                SELECT id, text, correct_option_id
                FROM questions
                WHERE session_id = ?
                ORDER BY position
                """,
                (session_id,),
            )
            questions = [
                Question(
                    id=row["id"],
                    text=row["text"],
                    correct_option_id=row["correct_option_id"],
                    options=options_by_question.get(row["id"], []),
                )
                for row in question_rows
            ]

        return Quiz(
            schema_version=session["schema_version"],
            title=session["title"],
            questions=questions,
        )
        
    def publish(self, session_id: str) -> bool:
        """Публикует черновик и устанавливает срок действия сессии.

        Срок истекает через шесть часов после публикации. Обе отметки
        сохраняются как целое число секунд с начала эпохи Unix.

        Args:
            session_id: ID черновика, возвращённый create_draft().

        Returns:
            True, если черновик опубликован. False, если сессия отсутствует
            или уже опубликована. Повторный вызов сохраняет исходный срок.

        Raises:
            sqlite3.Error: Не удалось записать или зафиксировать время публикации.
        """
        join_token = token_urlsafe(16)
        
        with self._transaction() as connection:
            result = connection.execute(
                """
                UPDATE quiz_sessions
                SET published_at = unixepoch('now'),
                    expires_at = unixepoch('now') + ?,
                    join_token = ?
                WHERE id = ? AND published_at IS NULL
                """,
                (SESSION_TTL_SECONDS, join_token, session_id),
            )
            published = result.rowcount == 1

        if published:
            logger.info("Сессия опубликована. session_id=%s.", session_id)
        return published
    
    def get_join_token(self, session_id: str) -> str | None:
        """Читает токен опубликованной сессии до истечения её срока.

        Args:
            session_id: Идентификатор сессии.

        Returns:
            Токен входа. Если сессия отсутствует, ещё не опубликована,
            уже истекла или токен отсутствует, возвращает None.

        Raises:
            sqlite3.Error: Не удалось прочитать токен из базы.
        """
        with self._transaction() as connection:
            row = connection.execute(
                f"""
                    SELECT join_token
                    FROM quiz_sessions
                    WHERE id = ?
                        AND published_at <= unixepoch("now")
                        AND expires_at > unixepoch("now")
                """,
                (session_id,),                
            ).fetchone()
            
        return row["join_token"] if row is not None else None
    
    def close_registration(self, session_id: str) -> bool:
        """Записывает время закрытия регистрации для действующей сессии.

        Args:
            session_id: ID сессии, возвращённый create_draft().

        Returns:
            True, если регистрация закрыта этим вызовом. False, если сессия
            отсутствует, ещё не открылась, уже истекла или регистрация закрыта.

        Raises:
            sqlite3.Error: Не удалось записать или зафиксировать время закрытия.
        """
        with self._transaction() as connection:
            result = connection.execute(
                """
                UPDATE quiz_sessions
                SET registration_closed_at = unixepoch('now')
                WHERE id = ? AND published_at <= unixepoch('now')
                  AND expires_at > unixepoch('now') AND registration_closed_at IS NULL
                """,
                (session_id,),
            )
            closed = result.rowcount == 1

        if closed:
            logger.info("Регистрация закрыта. session_id=%s.", session_id)
        return closed
    
    def register_participant(self, name: str, token: str) -> str | None:
        """Регистрирует участника, пока сессия принимает новых участников.

        Args:
            name: Проверенное вызывающим кодом непустое имя участника.
                Одинаковые имена в одной сессии допустимы.
            token: Общий токен входа. Регистр символов учитывается.

        Returns:
            Идентификатор участника после фиксации записи или None,
            если токен неизвестен, сессия недоступна либо регистрация закрыта.

        Raises:
            sqlite3.Error: Не удалось записать участника или зафиксировать транзакцию.            
        """
        participant_id = uuid4().hex
        
        with self._transaction() as connection:
            result = connection.execute(
                f"""
                    INSERT INTO participants (session_id, id, name)
                    SELECT id, ?, ?
                    FROM quiz_sessions
                    WHERE join_token = ?
                        AND published_at <= unixepoch("now")
                        AND expires_at > unixepoch("now")
                        AND registration_closed_at IS NULL
                """,
                (participant_id, name, token),               
            )
            registered = result.rowcount == 1
        return participant_id if registered else None
    
    def get_next_question(self, participant_id: str) -> PlayableQuestion | None:
        """Возвращает первый вопрос, на который участник ещё не ответил.

        Args:
            participant_id: Личный идентификатор, выданный при регистрации.

        Returns:
            Вопрос с вариантами ответа или None, если участник уже
            ответил на все вопросы действующей сессии.

        Raises:
            ParticipantUnavailableError: По идентификатору не удалось
                однозначно найти участника действующей сессии.
            sqlite3.Error: Не удалось прочитать данные сессии.
        """
        with self._transaction() as connection:
            session_id = self._require_active_participant(connection, participant_id)
            question = self._find_unanswered_question(connection, session_id, participant_id)
            
            if question is None:
                return None
            
            participants = connection.execute(
                f"""
                    SELECT p.session_id
                    FROM participants AS p
                    JOIN quiz_sessions AS s ON s.id = p.session_id
                    WHERE p.id = ?
                        AND s.published_at <= unixepoch("now")
                        AND s.expires_at > unixepoch("now")
                    LIMIT 2
                """,
                (participant_id,),
            ).fetchall()
            
            if len(participants) != 1:
                raise ParticipantUnavailableError(participant_id)
            
            session_id = participants[0]["session_id"]
            question = connection.execute(
                f"""
                    SELECT q.id, q.text
                    FROM questions AS q
                    WHERE q.session_id = ?
                        AND NOT EXISTS (
                            SELECT 1
                            FROM answers AS a
                            WHERE a.session_id = q.session_id
                                AND a.participant_id = ?
                                AND a.question_id = q.id
                        )
                    ORDER BY q.position ASC
                    LIMIT 1
                """,
                (session_id, participant_id),                
            ).fetchone()
            
            if question is None:
                return None
            
            option_rows = connection.execute(
                f"""
                    SELECT id, text
                    FROM answer_options 
                    WHERE session_id = ? AND question_id = ?
                    ORDER BY position
                """,
                (session_id, question["id"]),
            ).fetchall()
            
        return PlayableQuestion(
            id=question["id"],
            text=question["text"],
            options=[
                AnswerOption(id=row["id"], text=row["text"])
                for row in option_rows
            ],
        )          
            
    def finish_session(self, session_id: str) -> bool:
        """Удаляет опубликованную сессию после подтверждения администратора.

        Подтверждение обрабатывает вызывающий код. Если нужен PDF-отчёт,
        его экспортируют до вызова этого метода. SQLite в той же транзакции
        каскадно удаляет вопросы, варианты, участников и их ответы.
        Срок действия сессии и состояние регистрации на удаление не влияют.

        Args:
            session_id: ID сессии, возвращённый create_draft().

        Returns:
            True, если сессия удалена. False, если сессия отсутствует
            или ещё не опубликована.

        Raises:
            sqlite3.Error: Не удалось удалить сессию или зафиксировать транзакцию.
        """
        with self._transaction() as connection:
            result = connection.execute(
                """
                DELETE FROM quiz_sessions
                WHERE id = ? AND published_at IS NOT NULL
                """,
                (session_id,),
            )
            finished = result.rowcount == 1

        if finished:
            logger.info("Сессия завершена и удалена. session_id=%s.", session_id)
        return finished

    def delete_expired_sessions(self) -> int:
        """Удаляет все сессии с истёкшим сроком действия.

        Сессия подлежит удалению с секунды expires_at включительно.
        У черновиков expires_at равен NULL, поэтому они сохраняются.
        Связанные записи удаляются каскадно в той же транзакции.

        Returns:
            Число удалённых сессий без учёта связанных записей.
            Если просроченных сессий нет, возвращает 0.

        Raises:
            sqlite3.Error: Не удалось удалить сессии или зафиксировать транзакцию.
        """
        with self._transaction() as connection:
            result = connection.execute(
                """
                DELETE FROM quiz_sessions
                WHERE expires_at <= unixepoch('now')
                """
            )
            deleted_count = result.rowcount

        if deleted_count:
            logger.info("Удалено просроченных сессий: %d.", deleted_count)
        return deleted_count
    
    @staticmethod
    def _require_active_participant(
        connection: sqlite3.Connection,
        participant_id: str
        ) -> str:
        """Находит действующую сессию участника.

        Args:
            connection: Соединение с открытой транзакцией.
            participant_id: Личный идентификатор участника.

        Returns:
            Идентификатор действующей сессии.

        Raises:
            ParticipantUnavailableError: Участник действующей сессии
                отсутствует или найден неоднозначно.
            sqlite3.Error: Не удалось прочитать данные участника.
        """
        participants = connection.execute(
            f"""
                SELECT p.session_id
                FROM participants AS p
                JOIN quiz_sessions AS s ON s.id = p.session_id
                WHERE p.id = ?
                    AND s.published_at <= unixepoch("now")
                    AND s.expires_at > unixepoch("now")
                LIMIT 2
            """,
            (participant_id,)            
        ).fetchall()
        
        if len(participants) != 1:
            raise ParticipantUnavailableError 
        
        return participants[0]["session_id"]
    
    @staticmethod
    def _find_unanswered_question(
        connection: sqlite3.Connection,
        session_id: str,
        participant_id: str
        ) -> sqlite3.Row | None:
        """Выбирает первый вопрос без ответа по позиции в викторине.

        Args:
            connection: Соединение с открытой транзакцией.
            session_id: Идентификатор действующей сессии.
            participant_id: Идентификатор участника этой сессии.

        Returns:
            Строку с полями id и text или None, если все вопросы отвечены.

        Raises:
            sqlite3.Error: Не удалось прочитать вопросы или ответы.
        """
        return connection.execute(
            f"""
                SELECT q.id, q.text
                FROM questions AS q
                WHERE q.session_id = ?
                    AND NOT EXISTS (
                        SELECT 1
                        FROM answers AS a
                        WHERE a.session_id = q.session_id
                            AND a.participant_id = ?
                            AND a.question_id = q.id
                    )
                    ORDER BY q.position ASC
                    LIMIT 1
            """,
            (session_id, participant_id)
        ).fetchone()
        
    def submit_answer(
        self,
        participant_id: str,
        question_id: str,
        option_id: str
        ) -> None:
        """Сохраняет ответ участника на текущий вопрос.

        Args:
            participant_id: Личный идентификатор участника.
            question_id: Идентификатор вопроса из ответа API.
            option_id: Идентификатор выбранного варианта.

        Returns:
            None после записи ответа или при повторной отправке
            того же варианта в действующей сессии.

        Raises:
            ParticipantUnavailableError: Участник или сессия недоступны.
            AnswerConflictError: Отправлен ответ на другой вопрос
                или предпринята попытка изменить сохранённый ответ.
            InvalidAnswerOptionError: Вариант не принадлежит вопросу.
            sqlite3.Error: Не удалось прочитать, записать или зафиксировать данные.
        """
        with self._transaction(immediate=True) as connection:
            session_id = self._require_active_participant(connection, participant_id)
            
            # Проверяем повтор до поиска текущего вопроса: после первой
            # записи участник мог уже перейти дальше или закончить викторину
            saved_answer = connection.execute(
                f"""
                    SELECT option_id
                    FROM answers
                    WHERE session_id = ?
                        AND participant_id = ?
                        AND question_id = ?
                """,
                (session_id, participant_id, question_id)                
            ).fetchone()
            
            if saved_answer is not None:
                if saved_answer["option_id"] == option_id:
                    return
                raise AnswerConflictError("Ответ на этот вопрос уже сохранён.")
            
            question = self._find_unanswered_question(connection, session_id, participant_id)
            
            if question is None or question["id"] != question_id:
                raise AnswerConflictError("Этот вопрос сейчас недоступен для ответа.")
            
            # INSERT выполнится только если вариант найден у этого вопроса.
            result = connection.execute(
                f"""
                INSERT INTO answers (
                    session_id, participant_id, question_id, option_id
                )
                SELECT session_id, ?, question_id, id
                FROM answer_options
                WHERE session_id = ? AND question_id = ? AND id = ?
                """,
                (participant_id, session_id, question_id, option_id),
            )

            if result.rowcount == 0:
                raise InvalidAnswerOptionError(
                    "Вариант не принадлежит этому вопросу."
                )
    
    def get_participant_result(self, participant_id: str) -> ParticipantResult:
        """Возвращает текущий результат участника действующей сессии.

        Args:
            participant_id: Личный идентификатор, выданный при регистрации.

        Returns:
            Число вопросов, отвеченных вопросов и правильных ответов,
            а также признак завершённого прохождения.

        Raises:
            ParticipantUnavailableError: Участник действующей сессии
                отсутствует или найден неоднозначно.
            sqlite3.Error: Не удалось прочитать данные или завершить транзакцию.
        """
        with self._transaction() as connection:
            session_id = self._require_active_participant(connection, participant_id)
            
            # LEFT JOIN сохраняет в подсчёте вопросы, на которые ещё не ответили.
            row = connection.execute(
                f"""
                    SELECT 
                        COUNT(*) AS total_questions,
                        COUNT(a.question_id) AS answered_questions,
                        COUNT(
                            CASE WHEN a.option_id = q.correct_option_id THEN 1 END
                        ) AS correct_answers
                    FROM questions AS q
                    LEFT JOIN answers AS a
                        ON a.session_id = q.session_id
                        AND a.question_id = q.id
                        AND a.participant_id = ?
                    WHERE q.session_id = ?
                """,
                (participant_id, session_id)                
            ).fetchone()
            
            total_questions = row["total_questions"]
            answered_questions = row["answered_questions"]
            
            return ParticipantResult(
                total_questions=total_questions,
                answered_questions=answered_questions,
                correct_answers=row["correct_answers"],
                is_completed=answered_questions == total_questions                
            )
            
    def get_leaderboard(self, participant_id: str) -> LeaderboardResult:
        """Возвращает общую таблицу действующей сессии участника.

        Args:
            participant_id: Личный идентификатор запрашивающего участника.

        Returns:
            Число вопросов и текущие результаты всех участников сессии.
            Равные баллы дают одинаковое место.

        Raises:
            ParticipantUnavailableError: Участник действующей сессии
                отсутствует или найден неоднозначно.
            sqlite3.Error: Не удалось прочитать данные или завершить транзакцию.
        """
        with self._transaction() as connection:
            session_id = self._require_active_participant(connection, participant_id)
            
            total_questions = connection.execute(
                f"""
                    SELECT COUNT(*)
                    FROM questions
                    WHERE session_id = ?                
                """,
                (session_id,)               
            ).fetchone()[0]
            
            # Начинаем с участников, чтобы включить тех, кто ещё не отвечал.
            rows = self._load_leaderboard_rows(connection, session_id)
        
        return LeaderboardResult(
            total_questions=total_questions,
            entries = [
                LeaderboardEntry(
                    place=row["place"],
                    name=row["name"],
                    answered_questions=row["answered_questions"],
                    correct_answers=row["correct_answers"],
                    is_completed=row["answered_questions"] == total_questions,
                    is_me=row["participant_id"] == participant_id
                )
                for row in rows
            ]
        )    
        
    @staticmethod
    def _load_leaderboard_rows(connection: sqlite3.Connection, session_id: str) -> list[sqlite3.Row]:
        """Загружает баллы и места всех участников сессии.

        Args:
            connection: Соединение SQLite с открытой транзакцией чтения.
            session_id: Идентификатор сессии викторины.

        Returns:
            Строки с ID участника, именем, числом данных и правильных
            ответов, а также местом. При равных баллах участники делят
            место. Для сессии без участников возвращает пустой список.

        Raises:
            sqlite3.Error: SQLite не смогла выполнить запрос.
        """
        return connection.execute(
            f"""
            WITH scores AS (
                SELECT p.id AS participant_id,
                       p.name,
                       COUNT(a.question_id) AS answered_questions,
                       COUNT(CASE WHEN a.option_id = q.correct_option_id THEN 1 END)
                           AS correct_answers
                FROM participants AS p
                LEFT JOIN answers AS a
                    ON a.session_id = p.session_id AND a.participant_id = p.id
                LEFT JOIN questions AS q
                    ON q.session_id = a.session_id AND q.id = a.question_id
                WHERE p.session_id = ?
                GROUP BY p.id, p.name
            )
            SELECT participant_id, name, answered_questions, correct_answers,
                   DENSE_RANK() OVER (ORDER BY correct_answers DESC) AS place
            FROM scores
            ORDER BY place, name, participant_id
            """,
            (session_id,),
        ).fetchall()
        
        
    def get_session_report(self, session_id: str) -> SessionReport | None:
        """Собирает сводку и ответы участников из одного снимка базы.

        Args:
            session_id: Идентификатор сессии викторины.

        Returns:
            Отчёт с итогами и разбором каждого вопроса для каждого
            участника. Возвращает None для черновика, просроченной,
            удалённой или неизвестной сессии.

        Raises:
            sqlite3.Error: Не удалось открыть транзакцию или прочитать данные.
        """
        with self._transaction() as connection:
            session = connection.execute(
                f"""
                SELECT title, published_at, unixepoch('now') AS generated_at
                FROM quiz_sessions
                WHERE id = ?
                  AND published_at <= unixepoch('now')
                  AND expires_at > unixepoch('now')
                """,
                (session_id,),
            ).fetchone()
            
            if session is None:
                return None

            total_questions = connection.execute(
                "SELECT COUNT(*) FROM questions WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0]
            
            ranking_rows = self._load_leaderboard_rows(connection, session_id)
            
            answer_rows = connection.execute(
                f"""
                SELECT p.id AS participant_id,
                       q.position + 1 AS question_number,
                       q.text AS question_text,
                       chosen.text AS selected_answer,
                       correct.text AS correct_answer,
                       a.option_id = q.correct_option_id AS is_correct
                FROM participants AS p
                JOIN questions AS q ON q.session_id = p.session_id
                JOIN answer_options AS correct
                    ON correct.session_id = q.session_id
                    AND correct.question_id = q.id
                    AND correct.id = q.correct_option_id
                LEFT JOIN answers AS a
                    ON a.session_id = p.session_id
                    AND a.participant_id = p.id
                    AND a.question_id = q.id
                LEFT JOIN answer_options AS chosen
                    ON chosen.session_id = a.session_id
                    AND chosen.question_id = a.question_id
                    AND chosen.id = a.option_id
                WHERE p.session_id = ?
                ORDER BY p.id, q.position
                """,
                (session_id,),
            ).fetchall()

        answers_by_participant: dict[str, list[SessionReportAnswer]] = {}
        for row in answer_rows:
            is_correct = row["is_correct"]
            
            answer = SessionReportAnswer(
                question_number=row["question_number"],
                question_text=row["question_text"],
                selected_answer=row["selected_answer"],
                correct_answer=row["correct_answer"],
                is_correct=None if is_correct is None else bool(is_correct),
            )
            
            answers_by_participant.setdefault(row["participant_id"], []).append(answer)

        participants = [
            SessionReportParticipant(
                report_number=report_number,
                place=row["place"],
                name=row["name"],
                answered_questions=row["answered_questions"],
                correct_answers=row["correct_answers"],
                is_completed=row["answered_questions"] == total_questions,
                answers=answers_by_participant.get(row["participant_id"], []),
            )
            for report_number, row in enumerate(ranking_rows, start=1)
        ]
        return SessionReport(
            title=session["title"],
            published_at=datetime.fromtimestamp(session["published_at"], tz=UTC),
            generated_at=datetime.fromtimestamp(session["generated_at"], tz=UTC),
            total_questions=total_questions,
            total_participants=len(participants),
            completed_participants=sum(p.is_completed for p in participants),
            participants=participants
        )
        
    