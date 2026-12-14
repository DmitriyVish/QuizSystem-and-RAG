//  форма создания черновика.
const form = document.querySelector("#draft-form");
const tokenInput = document.querySelector("#admin-token");
const fileInput = document.querySelector("#quiz-file");
const submitButton = document.querySelector("#create-draft");
const result = document.querySelector("#draft-result");

/**
 * Показывает состояние запроса рядом с формой.
 * @param {string} message Текст для администратора.
 * @param {"pending" | "success" | "error"} kind Состояние операции.
 * @returns {void}
 */
function showResult(message, kind) {
    result.dataset.kind = kind;
    result.textContent = message;
}

/**
 * Преобразует ответ FastAPI в текст для формы.
 * @param {number} status HTTP-статус ответа.
 * @param {unknown} detail Поле detail из JSON-ответа.
 * @returns {string} Сообщение для администратора.
 */
function describeApiError(status, detail) {
    if (typeof detail === "string" && detail) {
        return detail;
    }

    if (Array.isArray(detail) && detail.length > 0) {
        return detail.map(({ loc, msg }) => {
            const field = Array.isArray(loc) ? loc.slice(1).join(" → ") : "";
            return field ? `${field}: ${msg}` : msg;
        }).join("\n");
    }

    return `Сервер не смог создать черновик (HTTP ${status}).`;
}

/**
 * Создаёт черновик викторины из выбранного JSON-файла.
 *
 * Проверяет наличие административного токена и файла,
 * читает содержимое файла, проверяет синтаксис JSON
 * и отправляет данные на сервер.
 *
 * После успешного создания черновика сохраняет информацию
 * о сессии в состоянии административной страницы.
 *
 * @param {SubmitEvent} event Событие отправки формы.
 * @returns {Promise<void>} Завершается после обработки запроса
 *     и обновления состояния интерфейса.
 *
 * @throws {SyntaxError} При некорректном синтаксисе JSON.
 *     Исключение обрабатывается внутри функции.
 * @throws {TypeError} При сетевой ошибке запроса fetch.
 *     Исключение обрабатывается внутри функции.
 */
async function createDraft(event) {
    event.preventDefault();

    // проверяем состояние выполняемой операции.
    if (adminState.isLoading) {
        return;
    }

    const token = tokenInput.value.trim();
    const file = fileInput.files?.[0];

    if (!token || !file) {
        showResult(
            "Введи токен администратора и выбери JSON-файл.",
            "error"
        );
        return;
    }

    // включаем состояние загрузки.
    setLoading(true);

    showResult("Создаём черновик…", "pending");

    try {
        const rawJson = await file.text();

        // сохраняем результат преобразования JSON.
        const quiz = JSON.parse(rawJson);

        const response = await fetch("/admin/sessions", {
            method: "POST",
            headers: {
                "Authorization": `Bearer ${token}`,
                "Content-Type": "application/json",
            },
            body: rawJson,
        });

        const data = await response.json().catch(() => null);

        if (!response.ok) {
            showResult(
                describeApiError(response.status, data?.detail),
                "error"
            );
            return;
        }

        if (typeof data?.session_id !== "string" || !data.session_id) {
            showResult(
                "Сервер вернул ответ без ID сессии.",
                "error"
            );
            return;
        }

        // сохраняем состояние после успешной проверки сервером.
        setDraftState(
            data.session_id,
            quiz.title.trim(),
            quiz.questions.length
        );

        showResult(
            `Черновик создан. ID сессии: ${data.session_id}`,
            "success"
        );

    } catch (error) {
        const message = error instanceof SyntaxError
            ? "Файл содержит некорректный JSON."
            : "Не удалось прочитать файл или связаться с сервером.";

        showResult(message, "error");

    } finally {
        // снимаем состояние загрузки при любом результате.
        setLoading(false);
    }
}

form.addEventListener("submit", createDraft);
submitButton.disabled = false;

/**
 * Состояние административной страницы викторины.
 *
 * @typedef {Object} AdminState
 * @property {string|null} sessionId Идентификатор текущей сессии.
 * @property {string|null} quizTitle Название викторины.
 * @property {number} questionCount Количество вопросов викторины.
 * @property {string|null} joinToken Токен регистрации участников.
 * @property {"empty"|"draft"|"published"|"tokenReady"|"registrationClosed"|"finished"} status
 *     Текущее состояние сессии в интерфейсе.
 * @property {boolean} isLoading Признак выполнения операции.
 */

// начальное состояние административной страницы.

/** @type {AdminState} */
const adminState = {
    sessionId: null,
    quizTitle: null,
    questionCount: 0,
    joinToken: null,
    status: "empty",
    isLoading: false,
};

// сохраняем информацию о созданном черновике.

/**
 * Обновляет состояние страницы после успешного создания черновика.
 *
 * Сохраняет идентификатор сессии, название викторины и количество
 * вопросов. Сбрасывает токен регистрации предыдущей сессии.
 *
 * @param {string} sessionId Идентификатор сессии, полученный от сервера.
 * @param {string} quizTitle Название проверенной викторины.
 * @param {number} questionCount Количество вопросов викторины.
 * @returns {void} Функция изменяет состояние страницы без возврата значения.
 */
function setDraftState(sessionId, quizTitle, questionCount) {
    adminState.sessionId = sessionId;
    adminState.quizTitle = quizTitle;
    adminState.questionCount = questionCount;
    adminState.joinToken = null;
    adminState.status = "draft";
}

// централизованное управление состоянием загрузки.

/**
 * Изменяет состояние загрузки административной страницы.
 *
 * Блокирует кнопку создания черновика на время выполнения
 * операции и восстанавливает её доступность после завершения.
 * Предотвращает повторную отправку формы во время обработки.
 *
 * @param {boolean} isLoading Признак выполнения операции.
 *     true — операция выполняется.
 *     false — операция завершена.
 * @returns {void} Изменяет состояние страницы и доступность кнопки.
 */
function setLoading(isLoading) {
    adminState.isLoading = isLoading;
    submitButton.disabled = isLoading;
}