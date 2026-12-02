from typing import Annotated, Self 
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic import model_validator 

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
      