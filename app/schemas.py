from typing import Annotated, Self 
from pydantic import(
                    BaseModel,
                    ConfigDict,
                    Field, 
                    StringConstraints,
                    model_validator,
                    AwareDatetime,
                    NonNegativeInt,
                    PositiveInt 
                )

NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1)
]

class QuizBaseModel(BaseModel):
    """Общие настройки проверки всех моделей викторины."""
    
    model_config = ConfigDict(strict=True, extra="forbid") 
    
class AnswerOption(QuizBaseModel):
    """Один вариант ответа.""" 
    
    id: NonEmptyString 
    text: NonEmptyString  
    
class Question(QuizBaseModel):
    """Вопрос с вариантами ответа и ссылкой на правильный вариант."""
     
    id: NonEmptyString
    text: NonEmptyString 
    options: list[AnswerOption] = Field(min_length=2) 
    correct_option_id: NonEmptyString 
    
    @model_validator(mode="after")
    def validate_options(self) -> Self:
        """Проверяет уникальность вариантов и наличие правильного ответа."""
        option_ids = {option.id for option in self.options}
        
        if len(option_ids) != len(self.options):
            raise ValueError(
                "Идентификаторы вариантов ответа должны быть уникальными "
                "внутри вопроса."
            )
            
        if self.correct_option_id not in option_ids:
            raise ValueError(
                "Правильный ответ должен ссылаться на существующий вариант."
            )
            
        return self 
    
class Quiz(QuizBaseModel):
    """Полное содержимое файла викторины."""
    
     # Сейчас поддерживаем только целочисленную версию 1.
    schema_version: int = Field(ge=1, le=1)
    title: NonEmptyString
    questions: list[Question] = Field(min_length=1)
    
    @model_validator(mode="after")
    def validate_question_ids(self) -> Self:
        """Проверяет уникальность идентификаторов вопросов."""
        question_ids = {question.id for question in self.questions}

        if len(question_ids) != len(self.questions):
            raise ValueError(
                "Идентификаторы вопросов должны быть уникальными "
                "внутри викторины."
            )

        return self  
    
class PlayableQuestion(BaseModel):
    """Вопрос для прохождения викторины.

    Attributes:
        id: Идентификатор вопроса.
        text: Текст вопроса.
        options: Варианты ответа в порядке, заданном в викторине.
    """
    id: str
    text: str
    options: list[AnswerOption]
    
class ParticipantResult(BaseModel):
    """Текущий результат участника викторины.

    Attributes:
        total_questions: Общее число вопросов в викторине.
        answered_questions: Число вопросов с сохранённым ответом.
        correct_answers: Число правильных ответов. Один ответ даёт один балл.
        is_completed: True, если участник ответил на все вопросы.
    """
    total_questions: int
    answered_questions: int
    correct_answers: int
    is_completed: bool
    
class LeaderboardEntry(BaseModel):
    """Текущий результат одного участника в общей таблице.

    Attributes:
        place: Место по числу правильных ответов, начиная с 1.
        name: Имя, указанное при регистрации.
        answered_questions: Число вопросов с сохранённым ответом.
        correct_answers: Число правильных ответов и текущий балл.
        is_completed: True, если участник ответил на все вопросы.
        is_me: True, если строка относится к запрашивающему участнику.
    """
    place: int
    name: str
    answered_questions: int
    correct_answers: int
    is_completed: bool
    is_me: bool
    
class LeaderboardResult(BaseModel):
    """Снимок общей таблицы результатов действующей сессии.

    Attributes:
        total_questions: Общее число вопросов в викторине.
        entries: Строки участников, упорядоченные по месту.
    """
    total_questions: int
    entries: list[LeaderboardEntry]
      
class SessionReportAnswer(BaseModel):
    """Ответ участника на вопрос для отчёта администратора.

    Attributes:
        question_number: Номер вопроса в исходном порядке, начиная с 1.
        question_text: Полная формулировка вопроса.
        selected_answer: Текст выбранного варианта или None,
            если участник ещё не ответил.
        correct_answer: Текст правильного варианта.
        is_correct: True для верного ответа, False для неверного,
            None для вопроса без ответа.
    """
    question_number: PositiveInt
    question_text: str
    selected_answer: str | None
    correct_answer: str
    is_correct: bool | None
    
class SessionReportParticipant(BaseModel):
    """Текущий результат участника с разбором всех вопросов.

    Attributes:
        report_number: Уникальный номер участника внутри отчёта.
        place: Место в общей таблице. Равные баллы дают одинаковое место.
        name: Имя, указанное при регистрации.
        answered_questions: Количество вопросов с сохранённым ответом.
        correct_answers: Количество верных ответов и текущий балл.
        is_completed: True, если участник ответил на все вопросы.
        answers: Разбор всех вопросов в исходном порядке, включая
            вопросы без ответа.
    """
    report_number: PositiveInt
    place: PositiveInt
    name: str
    answered_questions: NonNegativeInt
    correct_answers: NonNegativeInt
    is_completed: bool
    answers: list[SessionReportAnswer]
    
class SessionReport(BaseModel):
    """Хранит сводку сессии и подробные результаты её участников.

    Attributes:
        title: Название викторины.
        published_at: Время публикации с часовым поясом.
        generated_at: Время, на которое собраны данные отчёта,
            с часовым поясом.
        total_questions: Количество вопросов в викторине.
        total_participants: Количество зарегистрированных участников.
        completed_participants: Количество участников, ответивших
            на все вопросы.
        participants: Все зарегистрированные участники по порядку
            общей таблицы. Пустой список допустим.
    """
    title: str
    published_at: AwareDatetime
    generated_at: AwareDatetime
    total_questions: NonNegativeInt
    total_participants: NonNegativeInt
    completed_participants: NonNegativeInt
    participants: list[SessionReportParticipant]