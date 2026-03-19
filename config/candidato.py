from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class Candidato:
    # Dados pessoais
    nome: str = "Pedro Lucas Gomes Ramalho"
    email: str = "pedrowaap10@gmail.com"
    telefone: str = "(33) 99913-7186"
    endereco: str = "Rua Ademir Pina Sobrinho, 38 - Bairro Bela Vista"
    cidade: str = "Virgem da Lapa"
    estado: str = "MG"
    cep: str = "39630-000"
    linkedin: str = "linkedin.com/in/pedro-ramalho-45a59a395"
    github: str = "github.com/pedrowaap10"
    nascimento: str = "08/02/1997"
    nacionalidade: str = "Brasileiro"
    estado_civil: str = "Solteiro"

    # Resumo profissional
    resumo: str = (
        "Desenvolvedor Python com pós-graduação em Inteligência Artificial Aplicada (2025) "
        "e IA Computacional pela UFV (em andamento). Experiência com Python, SQL, FastAPI, "
        "Pandas, Machine Learning e LLMs. Projetos em automação, análise de dados e APIs REST."
    )

    # Habilidades
    habilidades: List[str] = field(
        default_factory=lambda: [
            "Python",
            "SQL",
            "PostgreSQL",
            "Pandas",
            "Machine Learning",
            "FastAPI",
            "Streamlit",
            "APIs REST",
            "Claude API",
            "LLMs",
            "Git/GitHub",
            "ETL",
            "Web Scraping",
            "NLP",
            "Dados Geoespaciais",
            "Backtesting",
            "Docker",
        ]
    )

    # Projetos
    projetos: List[Dict] = field(
        default_factory=lambda: [
            {
                "nome": "JobHunter AI",
                "descricao": "Sistema autônomo de candidatura a vagas usando FastAPI + Claude API + PostgreSQL",
                "tecnologias": ["FastAPI", "Claude API", "PostgreSQL", "Playwright"],
            },
            {
                "nome": "Localizador Mineral",
                "descricao": "Análise de dados geoespaciais da ANM com mapas interativos",
                "tecnologias": ["Python", "Dados Geoespaciais", "Folium", "Pandas"],
            },
            {
                "nome": "MEU-ROBO-TRADE",
                "descricao": "Bot de trading para Binance com CCXT e backtesting automatizado",
                "tecnologias": ["Python", "CCXT", "Binance API", "Backtesting"],
            },
        ]
    )

    # Formação
    formacao: List[Dict] = field(
        default_factory=lambda: [
            {
                "curso": "Pós-graduação em IA Computacional",
                "instituicao": "UFV - Universidade Federal de Viçosa",
                "ano": "Em andamento",
                "tipo": "Pós-graduação",
            },
            {
                "curso": "Pós-graduação em Análise de Dados",
                "instituicao": "Instituto de Ensino",
                "ano": "2026",
                "tipo": "Pós-graduação",
            },
            {
                "curso": "Pós-graduação em Inteligência Artificial Aplicada",
                "instituicao": "Instituto Líbano",
                "ano": "2025",
                "tipo": "Pós-graduação",
            },
            {
                "curso": "Bacharelado em Ciências Humanas",
                "instituicao": "UFVJM - Universidade Federal dos Vales do Jequitinhonha e Mucuri",
                "ano": "Concluído",
                "tipo": "Bacharelado",
            },
        ]
    )

    # Experiência
    experiencia: List[Dict] = field(
        default_factory=lambda: [
            {
                "cargo": "Assistente de Operações e Logística",
                "empresa": "FG Mineração",
                "periodo": "2018-2024",
                "descricao": "Gestão de operações logísticas, controle de estoque e análise de dados operacionais.",
            }
        ]
    )

    # Tipos de vaga alvo
    tipos_vaga: List[str] = field(
        default_factory=lambda: [
            "Desenvolvedor Back-End Júnior",
            "Analista de Dados Júnior",
            "Full Stack Júnior",
            "Engenheiro de Dados Júnior",
            "ML Engineer Júnior",
            "Desenvolvedor Python Júnior",
            "Data Engineer Júnior",
            "Cientista de Dados Júnior",
        ]
    )

    # Preferências
    modalidades: List[str] = field(default_factory=lambda: ["CLT", "PJ", "Remoto"])
    niveis: List[str] = field(default_factory=lambda: ["Júnior", "Trainee", "Estágio"])
    localizacao: str = "Brasil inteiro (remoto preferencial)"

    # Keywords de busca para scrapers
    keywords_busca: List[str] = field(
        default_factory=lambda: [
            "python developer",
            "desenvolvedor python",
            "analista de dados",
            "data analyst",
            "engenheiro de dados",
            "data engineer",
            "machine learning",
            "backend python",
            "fastapi developer",
            "junior python",
            "python junior",
            "ml engineer junior",
        ]
    )

    def texto_completo_perfil(self) -> str:
        """Gera texto completo do perfil para embeddings."""
        habilidades_str = ", ".join(self.habilidades)
        tipos_vaga_str = ", ".join(self.tipos_vaga)
        projetos_str = " | ".join(
            [
                f"{p['nome']}: {p['descricao']} ({', '.join(p['tecnologias'])})"
                for p in self.projetos
            ]
        )
        formacao_str = " | ".join(
            [f"{f['curso']} - {f['instituicao']} ({f['ano']})" for f in self.formacao]
        )
        exp_str = " | ".join(
            [
                f"{e['cargo']} na {e['empresa']} ({e['periodo']}): {e['descricao']}"
                for e in self.experiencia
            ]
        )

        return f"""
        CANDIDATO: {self.nome}
        RESUMO: {self.resumo}
        HABILIDADES: {habilidades_str}
        TIPOS DE VAGA ALVO: {tipos_vaga_str}
        PROJETOS: {projetos_str}
        FORMAÇÃO: {formacao_str}
        EXPERIÊNCIA: {exp_str}
        MODALIDADES: {', '.join(self.modalidades)}
        NÍVEL: {', '.join(self.niveis)}
        """


CANDIDATO = Candidato()
