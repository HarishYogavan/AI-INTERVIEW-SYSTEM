import random
import re

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "your",
    "that",
    "this",
    "what",
    "when",
    "why",
    "how",
    "is",
    "are",
    "a",
    "an",
    "to",
    "of",
    "in",
    "on",
    "it",
    "be",
    "used",
    "can",
    "helps",
    "help",
    "by",
    "means",
    "support",
    "supports",
    "concept",
    "concepts",
    "allow",
    "allows",
    "data",
    "model",
    "web",
    "page",
    "pages",
}


def tokenize(text):
    tokens = re.findall(r"[a-zA-Z]{2,}", text.lower())
    return [token for token in tokens if token not in STOPWORDS]


def extract_keywords(text):
    tokens = tokenize(text)
    return list(dict.fromkeys(tokens))


def evaluate_answer(question, user_answer, expected_answer):
    expected_keywords = extract_keywords(expected_answer or question)
    user_keywords = extract_keywords(user_answer)
    common_keywords = [kw for kw in expected_keywords if kw in user_keywords]
    missing_keywords = [kw for kw in expected_keywords if kw not in user_keywords]

    vectorizer = TfidfVectorizer(stop_words="english")
    docs = [user_answer or "", expected_answer or question or ""]
    tfidf = vectorizer.fit_transform(docs)
    similarity = float(cosine_similarity(tfidf[0:1], tfidf[1:2])[0][0])

    overlap_ratio = len(common_keywords) / len(expected_keywords) if expected_keywords else 0.0
    score = round(min(100, max(0, (0.6 * similarity + 0.4 * overlap_ratio) * 100)))

    if not user_answer.strip():
        score = 0
        feedback = "Please provide a more detailed answer to improve your score."
    elif score >= 85:
        feedback = "Excellent answer. You covered the key concepts clearly."
    elif score >= 65:
        feedback = "Good explanation. Add a few more technical details to strengthen it."
    else:
        feedback = "Your answer is a good start. Add more depth and include the core keywords."

    if missing_keywords:
        feedback += f" Include concepts like {', '.join(missing_keywords[:4])}."

    return {
        "score": score,
        "feedback": feedback,
        "missing_keywords": missing_keywords[:5],
    }


def extract_skills(resume_text):
    text = resume_text.lower()
    skill_map = {
        "Python": ["python", "flask", "django", "pandas"],
        "Data Analysis": ["sql", "excel", "analysis", "statistics"],
        "Machine Learning": ["machine learning", "scikit", "tensorflow", "pytorch"],
        "Web Development": ["html", "css", "javascript", "react"],
        "Communication": ["communication", "leadership", "presentation"],
        "Java": ["java ", "spring", "hibernate", "j2ee"],
        "C++": ["c++", "cpp", "stl"],
        "JavaScript": ["javascript", "typescript", "node", "vue", "angular"],
        "Cloud/DevOps": ["aws", "azure", "gcp", "docker", "kubernetes", "ci/cd", "jenkins"],
        "Databases": ["mysql", "postgres", "mongodb", "nosql", "database design"],
        "Data Structures & Algorithms": ["data structures", "algorithms", "leetcode", "competitive programming"],
        "System Design": ["system design", "microservices", "scalability", "architecture"],
        "Testing/QA": ["testing", "unit test", "selenium", "qa", "automation testing"],
        "Mobile Development": ["android", "ios", "flutter", "react native", "swift", "kotlin"],
        "Project Management": ["scrum", "agile", "jira", "project management", "product management"],
        "Cybersecurity": ["security", "penetration testing", "cybersecurity", "encryption"],
        "UI/UX Design": ["ui/ux", "figma", "user experience", "wireframe", "design system"],
        "Networking": ["networking", "tcp/ip", "dns", "vpn", "network security"],
        "Business Analysis": ["business analysis", "requirements gathering", "stakeholder"],
        "Sales/Marketing": ["sales", "marketing", "seo", "digital marketing", "crm"],
    }
    matched = []
    for skill, keywords in skill_map.items():
        if any(keyword in text for keyword in keywords):
            matched.append(skill)
    return matched or ["Problem Solving", "Communication"]


def score_resume(resume_text, skills):
    """Give the resume a score out of 100 and a short analysis, based on simple heuristics."""
    text = resume_text or ""
    lower = text.lower()
    word_count = len(text.split())

    length_score = 15 if word_count >= 250 else (10 if word_count >= 120 else 5)
    skills_score = min(30, len(skills) * 5)

    action_verbs = ["led", "built", "developed", "designed", "improved", "managed", "created", "launched", "optimized", "implemented"]
    verb_hits = sum(1 for v in action_verbs if v in lower)
    impact_score = min(20, verb_hits * 3)

    metric_hits = len(re.findall(r"\d+%|\d+\s?(users|projects|clients|years|x)\b", lower))
    metrics_score = min(15, metric_hits * 4)

    sections = ["experience", "education", "project", "skill", "certification"]
    section_hits = sum(1 for s in sections if s in lower)
    structure_score = min(20, section_hits * 4)

    total = length_score + skills_score + impact_score + metrics_score + structure_score
    total = max(0, min(100, total))

    strengths, improvements = [], []
    if skills_score >= 20:
        strengths.append(f"Strong, varied skill set detected ({len(skills)} areas: {', '.join(skills[:6])}).")
    else:
        improvements.append("Add more specific technical skills and tools you've used.")

    if impact_score >= 12:
        strengths.append("Good use of action verbs (led, built, developed, etc.) showing ownership.")
    else:
        improvements.append("Use more action verbs to describe what you personally did, not just responsibilities.")

    if metrics_score >= 8:
        strengths.append("Includes measurable impact (numbers/percentages) — this stands out to recruiters.")
    else:
        improvements.append("Quantify your achievements with numbers (e.g., 'improved performance by 30%').")

    if structure_score >= 12:
        strengths.append("Resume covers standard sections (experience, education, projects, skills).")
    else:
        improvements.append("Make sure your resume clearly labels Experience, Education, Projects, and Skills sections.")

    if length_score < 15:
        improvements.append("Resume looks short — add more detail on projects and responsibilities.")

    return {
        "score": total,
        "strengths": strengths,
        "improvements": improvements or ["Solid resume overall — keep it updated with recent achievements."],
    }


TECHNICAL_QUESTION_BANK = {
    "Python": [
        "Explain how you would build a Flask API for a real-world application.",
        "What is the difference between a list and a tuple in Python, and when would you use each?",
        "How does Python's garbage collection work?",
        "Explain decorators in Python with an example use case.",
    ],
    "Data Analysis": [
        "How would you analyze a dataset to identify trends and anomalies?",
        "Explain the difference between correlation and causation with an example.",
        "How would you handle missing data in a dataset?",
    ],
    "Machine Learning": [
        "Describe how you would evaluate a machine learning model for bias and accuracy.",
        "Explain overfitting and how you would prevent it.",
        "What's the difference between supervised and unsupervised learning?",
    ],
    "Web Development": [
        "How would you make a website responsive across mobile and desktop devices?",
        "Explain the difference between REST and GraphQL APIs.",
        "How do you optimize a web page's load time?",
    ],
    "Java": [
        "Explain the difference between an abstract class and an interface in Java.",
        "How does garbage collection work in the JVM?",
    ],
    "C++": [
        "Explain the difference between stack and heap memory allocation.",
        "What are smart pointers and why are they useful in C++?",
    ],
    "JavaScript": [
        "Explain closures in JavaScript with an example.",
        "What's the difference between '==' and '===' in JavaScript?",
    ],
    "Cloud/DevOps": [
        "Explain the difference between a container and a virtual machine.",
        "How would you design a CI/CD pipeline for a web application?",
    ],
    "Databases": [
        "Explain normalization in relational databases.",
        "When would you choose a NoSQL database over a relational one?",
    ],
    "Data Structures & Algorithms": [
        "Explain the difference between BFS and DFS traversal.",
        "How would you detect a cycle in a linked list?",
    ],
    "System Design": [
        "How would you design a URL shortening service?",
        "Explain how you would scale a web application to handle 1 million users.",
    ],
    "Testing/QA": [
        "What's the difference between unit testing and integration testing?",
        "How would you design a test plan for a new feature?",
    ],
    "Mobile Development": [
        "How would you optimize a mobile app's battery and memory usage?",
        "Explain the app lifecycle on your preferred mobile platform.",
    ],
    "Project Management": [
        "How do you handle a project that's falling behind schedule?",
        "Explain how you'd run a sprint planning meeting.",
    ],
    "Cybersecurity": [
        "Explain the difference between authentication and authorization.",
        "How would you secure an API against common attacks?",
    ],
    "UI/UX Design": [
        "How do you approach designing for accessibility?",
        "Walk through your process for user research before designing a feature.",
    ],
    "Networking": [
        "Explain the difference between TCP and UDP.",
        "What happens when you type a URL into a browser and press enter?",
    ],
    "Business Analysis": [
        "How would you gather requirements from a non-technical stakeholder?",
        "Describe how you'd prioritize conflicting business requirements.",
    ],
    "Sales/Marketing": [
        "How would you measure the success of a marketing campaign?",
        "Describe your approach to handling a difficult client objection.",
    ],
    "Communication": [
        "Tell me about a time you had to explain a technical concept to a non-technical audience.",
    ],
}

CODING_QUESTION_BANK = [
    "Write a function to reverse a string without using built-in reverse methods.",
    "Write a function to check if a given string is a palindrome.",
    "Write a function to find the second largest number in an array.",
    "Write a function to check whether two strings are anagrams of each other.",
    "Write a function to remove duplicates from a sorted array in place.",
    "Write a function to find the missing number in an array of 1 to n.",
    "Write a function that returns the first non-repeating character in a string.",
    "Write a function to merge two sorted arrays into one sorted array.",
    "Write a function to find all pairs in an array that sum to a target value.",
    "Write a function to implement binary search on a sorted array.",
    "Write a function to count the frequency of each word in a sentence.",
    "Write a function to flatten a nested list.",
]

MCQ_BANK = [
    {"question": "What is the time complexity of binary search?", "options": ["O(n)", "O(log n)", "O(n^2)", "O(1)"], "answer": "O(log n)"},
    {"question": "Which data structure uses FIFO order?", "options": ["Stack", "Queue", "Tree", "Graph"], "answer": "Queue"},
    {"question": "In Python, which of these is immutable?", "options": ["List", "Dictionary", "Tuple", "Set"], "answer": "Tuple"},
    {"question": "Which HTTP method is idempotent?", "options": ["POST", "GET", "PATCH", "CONNECT"], "answer": "GET"},
    {"question": "What does SQL 'JOIN' do?", "options": ["Deletes rows", "Combines rows from two tables", "Sorts a table", "Creates an index"], "answer": "Combines rows from two tables"},
    {"question": "Which sorting algorithm has the best average time complexity?", "options": ["Bubble sort", "Merge sort", "Selection sort", "Insertion sort"], "answer": "Merge sort"},
    {"question": "What does 'CSS' stand for?", "options": ["Computer Style Sheets", "Cascading Style Sheets", "Creative Style System", "Colorful Style Sheets"], "answer": "Cascading Style Sheets"},
    {"question": "Which of these is NOT a NoSQL database?", "options": ["MongoDB", "Redis", "PostgreSQL", "Cassandra"], "answer": "PostgreSQL"},
    {"question": "What is the default port for HTTPS?", "options": ["80", "8080", "443", "21"], "answer": "443"},
    {"question": "Which keyword declares a constant in JavaScript?", "options": ["var", "let", "const", "static"], "answer": "const"},
    {"question": "What does 'API' stand for?", "options": ["Application Programming Interface", "Automated Program Instruction", "Application Process Integration", "Active Programming Index"], "answer": "Application Programming Interface"},
    {"question": "Which of these is a version control system?", "options": ["Docker", "Git", "Jenkins", "Kubernetes"], "answer": "Git"},
]


def generate_questions_from_skills(skills, count=6):
    if not skills:
        skills = ["Problem Solving"]
    pool = []
    for skill in skills:
        pool.extend(TECHNICAL_QUESTION_BANK.get(skill, [f"Tell me about your experience with {skill.lower()} in a professional project."]))
    if not pool:
        pool = ["Tell me about a challenging problem you solved recently."]
    out = []
    i = 0
    while len(out) < count:
        out.append(pool[i % len(pool)])
        i += 1
    return out[:count]


def generate_coding_questions(count=6):
    out = []
    i = 0
    while len(out) < count:
        out.append(CODING_QUESTION_BANK[i % len(CODING_QUESTION_BANK)])
        i += 1
    return out[:count]


def generate_mcq_questions(count=6, shuffle_options=True):
    out = []
    i = 0
    while len(out) < count:
        item = dict(MCQ_BANK[i % len(MCQ_BANK)])
        options = list(item["options"])
        if shuffle_options:
            random.shuffle(options)
        item["options"] = options
        out.append(item)
        i += 1
    return out[:count]


def default_expected_answer(question):
    if "flask" in question.lower():
        return "A well-structured Flask app follows routes, models, templates, and clear separation of concerns."
    if "dataset" in question.lower() or "analyze" in question.lower():
        return "A strong analysis explains the goal, data quality, methods, and business insight."
    if "machine learning" in question.lower() or "model" in question.lower():
        return "A good answer mentions data quality, evaluation metrics, bias, and generalization."
    if "responsive" in question.lower():
        return "Responsive design uses flexible layouts, media queries, and mobile-first practices."
    return "A strong answer should include examples, reasoning, and the main concepts involved."


def generate_follow_up_question(question, answer, role="Python Developer", company="Product Companies"):
    answer_text = (answer or "").lower()
    if "project" in answer_text or "built" in answer_text or "created" in answer_text:
        return "What challenges did you face during that project and how did you solve them?"
    if "algorithm" in answer_text or "model" in answer_text or "machine learning" in role.lower():
        return "Which algorithm did you choose and why was it the best fit for the problem?"
    if "sql" in answer_text or "query" in answer_text or "database" in answer_text:
        return "Can you walk me through how you optimized that query or handled performance issues?"
    if "python" in role.lower() or "python" in answer_text:
        return "Can you explain a real-world scenario where Python helped you deliver value?"
    if "startup" in company.lower():
        return "How would you prioritize delivery speed and reliability in a startup environment?"
    return "Can you elaborate on a specific example and explain the impact of your work?"


def generate_company_questions(role, company, difficulty, skills=None):
    company = company or "Product Companies"
    difficulty = (difficulty or "Beginner").lower()
    base = []
    if company.lower().startswith("product"):
        base.append(f"How would you contribute to a product team building {role.lower()} features?")
        base.append("Describe how you would balance speed, quality, and customer feedback.")
        if difficulty == "advanced":
            base.append("How would you design for scale while keeping the team's release velocity high?")
    elif company.lower().startswith("service"):
        base.append("How would you handle client requirements and changing priorities in a service environment?")
        base.append("Describe your approach to collaborating with cross-functional stakeholders.")
        if difficulty == "advanced":
            base.append("How would you manage a multi-client engagement with conflicting SLAs?")
    else:
        base.append("How would you adapt quickly in a fast-moving startup environment?")
        base.append("Describe a time you worked with limited resources to deliver a high-impact result.")
        if difficulty == "advanced":
            base.append("How would you decide what to build first with only a few weeks of runway visibility?")
    if difficulty == "beginner":
        base = base[:2]
    return base


def analyze_skill_gap(skills, scores, role):
    levels = {}
    if skills:
        for skill in skills:
            levels[skill] = min(95, 70 + len(skill) * 2)
    else:
        levels = {
            "Python": 78,
            "SQL": 62,
            "Machine Learning": 55,
            "Communication": 74,
        }

    average_score = sum(scores) / len(scores) if scores else 70
    if role.lower().startswith("data"):
        levels.setdefault("SQL", max(40, int(average_score - 8)))
        levels.setdefault("Statistics", max(35, int(average_score - 12)))
    elif "machine learning" in role.lower() or "scientist" in role.lower():
        levels.setdefault("Machine Learning", max(40, int(average_score - 10)))
        levels.setdefault("Statistics", max(35, int(average_score - 12)))
    else:
        levels.setdefault("Problem Solving", max(40, int(average_score - 6)))

    improvements = []
    if "SQL" not in levels and "Data Analysis" in skills:
        improvements.append("Practice SQL joins and aggregations")
    if "Machine Learning" in levels or "Statistics" in levels:
        improvements.append("Review model evaluation and statistics basics")
    if "Communication" not in levels:
        improvements.append("Improve structured storytelling in answers")
    if not improvements:
        improvements = ["Practice concise examples", "Improve confidence under pressure"]

    return {"levels": levels, "improvements": improvements}


def recommend_roles(skills, score):
    skill_set = set(skills or [])
    roles = []
    if "Python" in skill_set or "Machine Learning" in skill_set:
        roles.append(("Python Developer", 82))
        roles.append(("ML Engineer", 71))
    if "Data Analysis" in skill_set or "Python" in skill_set:
        roles.append(("Data Analyst", 84))
    if "Web Development" in skill_set:
        roles.append(("Web Developer", 79))
    if not roles:
        roles = [("Data Analyst", 78), ("Python Developer", 74), ("ML Engineer", 65)]
    if score >= 80:
        roles = [(name, min(95, percent + 5)) for name, percent in roles]
    return [{"role": name, "match": percent} for name, percent in roles[:3]]


def generate_learning_resources(improvements):
    resources = []
    for item in improvements:
        if "SQL" in item:
            resources.append({"title": "SQL Joins Practice", "link": "https://www.sqlbolt.com/"})
        elif "Machine Learning" in item or "Statistics" in item:
            resources.append({"title": "ML Basics", "link": "https://scikit-learn.org/stable/tutorial/index.html"})
        else:
            resources.append({"title": "Communication Tips", "link": "https://www.indeed.com/career-advice/interviewing/how-to-answer-interview-questions"})
    return resources[:3]


def get_achievements(user_id):
    return ["First Interview", "Python Expert", "7-Day Streak"]


def explain_mistake(question, user_answer, expected_answer, missing_keywords, score):
    """For a wrong/weak answer, explain *why* the ideal answer is right, not just what it is."""
    if score >= 85:
        return "You already covered the key ideas here — nothing to correct."

    parts = [f"The ideal answer centers on: {expected_answer.strip()}" if expected_answer else ""]
    if missing_keywords:
        parts.append(
            f"Your answer didn't mention {', '.join(missing_keywords[:4])}, which is why it scored lower — "
            f"these are the concepts the question is specifically testing for."
        )
    if user_answer and user_answer.strip():
        parts.append(
            "Compare your answer against the ideal one above: look for the specific mechanism or reasoning "
            "you skipped, not just extra words to add."
        )
    else:
        parts.append("No answer was given, so none of the required concepts could be credited.")
    return " ".join(p for p in parts if p)


def explain_simple(expected_answer):
    """A beginner-level rewrite of the ideal answer: shorter sentences, no jargon-first phrasing."""
    if not expected_answer:
        return "No simplified explanation is available for this question yet."
    sentence = expected_answer.strip().rstrip(".")
    return (
        f"In simple terms: {sentence[0].lower()}{sentence[1:]}. "
        "Think of it as the basic 'what it is' and 'why it matters' — you can add technical depth once this feels natural."
    )


def pick_next_difficulty(recent_scores):
    """Lightweight adaptive-difficulty signal: look at the last 2 scores in this round."""
    if len(recent_scores) < 1:
        return "same"
    last_two = recent_scores[-2:]
    avg = sum(last_two) / len(last_two)
    if avg >= 80:
        return "harder"
    if avg <= 40:
        return "easier"
    return "same"
