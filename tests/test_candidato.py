from config.candidato import Candidato


def test_texto_completo_perfil_inclui_blocos_principais():
    candidato = Candidato()

    texto = candidato.texto_completo_perfil()

    assert "CANDIDATO:" in texto
    assert "HABILIDADES:" in texto
    assert "PROJETOS:" in texto
    assert "FORMAÇÃO:" in texto
    assert "EXPERIÊNCIA:" in texto


def test_keywords_de_busca_nao_esta_vazia():
    candidato = Candidato()

    assert candidato.keywords_busca
    assert "python developer" in candidato.keywords_busca
