"""Загрузка и проверка файла викторины.""" 

import argparse 
import logging 
from pathlib import Path
from pydantic import ValidationError
from app.schemas import Quiz 

logger = logging.getLogger(__name__)

def load_quiz(path: Path) -> Quiz:
    """Читает JSON в UTF-8 и возвращает проверенную модель викторины.

    Ошибки чтения, кодировки и проверки передаются вызывающему коду.
    """ 
    content = path.read_text(encoding='utf-8-sig')
    return Quiz.model_validate_json(content)

def main() -> int:
    """Проверяет указанный файл и возвращает код завершения программы."""
    parser = argparse.ArgumentParser(
        description="Проверка JSON-файла викторины QuizSystem."
    )
    parser.add_argument(
        "path",
        type=Path,
        help="Путь к файлу JSON."
    )
    args = parser.parse_args()
    quiz_path: Path = args.path 
    
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s"
    )
    
    logger.info("Начата проверка файла викторины.")
    
    try:
        quiz = load_quiz(quiz_path)
    except UnicodeDecodeError:
        logger.error("Не удалось прочитать текст. Сохраните файл в UTF-8.")
        return 1
    except OSError as e:
        logger.error(
            "Не удалось открыть или прочитать файл. Тип ошибки: %s.",
            type(e).__name__
        )
        return 1
    except ValidationError as e:
        logger.error(
            "Файл не прошёл проверку. Количество ошибок: %d.",
            e.error_count()
        )
        
        # Выводим расположение и описание ошибки без содержимого файла.
        for error in e.errors(
            include_input=False,
            include_context=False,
            include_url=False
        ):
            location = ".".join(str(part) for part in error["loc"])
            logger.error(
                "Поле %s — %s",
                location or "<корень>",
                error["msg"],
            )
        return 1
    
    logger.info(
        "Викторина успешно проверена. Количество вопросов: %d.",
        len(quiz.questions)                
            )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())