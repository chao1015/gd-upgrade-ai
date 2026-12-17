"""集中导入所有模型，确保 Base.metadata 完整（建表与测试都依赖这一点）。"""

from app.models.account import User, UserConfig
from app.models.content import KnowledgeNode, Question, StudyMaterial, Subject, question_nodes
from app.models.exam_bank import (
    CandidateRevision,
    ExamPaper,
    ExamPaperFile,
    ExamPaperPage,
    ParseBatch,
    ParseQualityReview,
    QuestionCandidate,
    SyllabusDocument,
)
from app.models.learning import NodeProgress, Plan, PlanTask, ReviewItem, ReviewLog, StudySession
from app.models.misc import (
    AccessLog,
    AICustomModel,
    AIMessage,
    AIThread,
    AIUsageLog,
    AppConfig,
    Attachment,
    Note,
)
from app.models.practice import (
    CodeSubmission,
    Exam,
    ExamQuestion,
    Mistake,
    PracticeItem,
    PracticeSession,
)
from app.models.reading import ReadingArticle, ReadingUserProgress, ReadingWordOccurrence
from app.models.vocab import (
    VocabAiNote,
    VocabBook,
    VocabMistake,
    VocabProgress,
    VocabReviewLog,
    VocabWord,
)

__all__ = [
    "User",
    "UserConfig",
    "AccessLog",
    "CandidateRevision",
    "ExamPaper",
    "ExamPaperFile",
    "ExamPaperPage",
    "ParseBatch",
    "ParseQualityReview",
    "QuestionCandidate",
    "SyllabusDocument",
    "AICustomModel",
    "AIMessage",
    "AIThread",
    "AIUsageLog",
    "AppConfig",
    "Attachment",
    "CodeSubmission",
    "Exam",
    "ExamQuestion",
    "KnowledgeNode",
    "Mistake",
    "Note",
    "NodeProgress",
    "Plan",
    "PlanTask",
    "PracticeItem",
    "PracticeSession",
    "Question",
    "ReadingArticle",
    "ReadingUserProgress",
    "ReadingWordOccurrence",
    "ReviewItem",
    "ReviewLog",
    "StudyMaterial",
    "StudySession",
    "Subject",
    "VocabAiNote",
    "VocabBook",
    "VocabMistake",
    "VocabProgress",
    "VocabReviewLog",
    "VocabWord",
    "question_nodes",
]
