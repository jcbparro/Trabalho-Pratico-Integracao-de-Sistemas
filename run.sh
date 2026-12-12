#!/usr/bin/env sh
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$SCRIPT_DIR"

CR="$(printf '\r')"
TAB="$(printf '\t')"
WS=" $TAB"
BOM="$(printf '\357\273\277')"

_analisar_valor_env() {
    _bruto="$1"
    _valor="${_bruto#"${_bruto%%[!$WS]*}"}"
    _valor_trim="${_valor%"${_valor##*[!$WS]}"}"
    _aspas_simples=0
    case "$_valor_trim" in
        \"*\"*)
            _resto="${_valor_trim#\"}"
            _pos="${_resto#*\"}"
            _pos_trim="${_pos#"${_pos%%[!$WS]*}"}"
            if [ -z "$_pos_trim" ] || [ "${_pos_trim#\#}" != "$_pos_trim" ]; then
                _valor="${_resto%%\"*}"
            else
                case "$_valor_trim" in
                    \"*\") _valor="${_valor_trim#\"}"; _valor="${_valor%\"}" ;;
                    *) _valor="$_valor_trim" ;;
                esac
            fi
            ;;
        \'*\'*)
            _resto="${_valor_trim#\'}"
            _pos="${_resto#*\'}"
            _pos_trim="${_pos#"${_pos%%[!$WS]*}"}"
            if [ -z "$_pos_trim" ] || [ "${_pos_trim#\#}" != "$_pos_trim" ]; then
                _valor="${_resto%%\'*}"
                _aspas_simples=1
            else
                case "$_valor_trim" in
                    \'*\') _valor="${_valor_trim#\'}"; _valor="${_valor%\'}" ;;
                    *) _valor="$_valor_trim" ;;
                esac
            fi
            ;;
        *)
            case "$_valor_trim" in
                *" #"*) _valor_trim="${_valor_trim%% #*}" ;;
            esac
            case "$_valor_trim" in
                *"$TAB#"*) _valor_trim="${_valor_trim%%"$TAB#"*}" ;;
            esac
            _valor="${_valor_trim%"${_valor_trim##*[!$WS]}"}"
            ;;
    esac
}

ler_var_env() {
    _arquivo="$1"
    _alvo="$2"
    _encontrado=1
    _resultado=""

    while IFS= read -r _linha || [ -n "$_linha" ]; do
        _linha="${_linha%"$CR"}"
        _linha="${_linha#"$BOM"}"
        _sem_esp="${_linha#"${_linha%%[!$WS]*}"}"
        case "$_sem_esp" in
            ""|"#"*) continue ;;
            *=*) ;;
            *) continue ;;
        esac
        _chave="${_sem_esp%%=*}"
        _chave="${_chave%"${_chave##*[!$WS]}"}"
        [ "$_chave" = "$_alvo" ] || continue
        _analisar_valor_env "${_sem_esp#*=}"
        if [ "$_aspas_simples" -eq 0 ]; then
            case "$_valor" in
                *'$'*)
                    echo "Erro: variável '$_alvo' em $_arquivo contém '\$' fora de aspas simples." >&2
                    return 2
                    ;;
            esac
        fi
        _encontrado=0
        _resultado="$_valor"
    done < "$_arquivo"

    [ "$_encontrado" -eq 0 ] || return 1
    printf '%s' "$_resultado"
}

validar_cifrao_env() {
    _arquivo="$1"
    while IFS= read -r _linha || [ -n "$_linha" ]; do
        _linha="${_linha%"$CR"}"
        _linha="${_linha#"$BOM"}"
        _sem_esp="${_linha#"${_linha%%[!$WS]*}"}"
        case "$_sem_esp" in
            ""|"#"*) continue ;;
            *=*) ;;
            *) continue ;;
        esac
        _chave="${_sem_esp%%=*}"
        _chave="${_chave%"${_chave##*[!$WS]}"}"
        _analisar_valor_env "${_sem_esp#*=}"
        if [ "$_aspas_simples" -eq 0 ]; then
            case "$_valor" in
                *'$'*)
                    echo "Erro: variável '$_chave' em $_arquivo contém '\$' fora de aspas simples." >&2
                    exit 1
                    ;;
            esac
        fi
    done < "$_arquivo"
}

exigir_var() {
    _arquivo="$1"
    _var="$2"
    _rc=0
    _val="$(ler_var_env "$_arquivo" "$_var")" || _rc=$?
    if [ "$_rc" -eq 2 ]; then
        exit 1
    fi
    if [ "$_rc" -ne 0 ] || [ -z "${_val#"${_val%%[!$WS]*}"}" ]; then
        echo "Erro: defina a variável obrigatória $_var em $_arquivo." >&2
        exit 1
    fi
}

comparar_var() {
    _arq1="$1"
    _arq2="$2"
    _var="$3"
    _v1="$(ler_var_env "$_arq1" "$_var")"
    _v2="$(ler_var_env "$_arq2" "$_var")"
    if [ "$_v1" != "$_v2" ]; then
        echo "Erro: variável '$_var' diverge entre $_arq1 e $_arq2." >&2
        exit 1
    fi
}

for _arquivo in .env.db .env.api .env.controlador; do
    if [ ! -f "$_arquivo" ]; then
        echo "Erro: arquivo $_arquivo não encontrado na raiz do projeto." >&2
        echo "Crie-o a partir do modelo: cp ${_arquivo}-example $_arquivo" >&2
        exit 1
    fi
    validar_cifrao_env "$_arquivo"
done

for _var in POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD; do
    exigir_var ".env.db" "$_var"
done

for _var in POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD API_KEY ADMIN_USER ADMIN_PASSWORD OPERADOR_USER OPERADOR_PASSWORD PROVISIONADOR_USER PROVISIONADOR_PASSWORD; do
    exigir_var ".env.api" "$_var"
done

for _var in API_KEY PROVISIONADOR_USER PROVISIONADOR_PASSWORD CONTROLADOR_PASSWORD; do
    exigir_var ".env.controlador" "$_var"
done

for _var in POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD; do
    comparar_var ".env.db" ".env.api" "$_var"
done

for _var in API_KEY PROVISIONADOR_USER PROVISIONADOR_PASSWORD; do
    comparar_var ".env.api" ".env.controlador" "$_var"
done

_pg_user="$(ler_var_env ".env.db" "POSTGRES_USER")"
case "$_pg_user" in
    pg_*)
        echo "Erro: POSTGRES_USER não pode iniciar com 'pg_'." >&2
        exit 1
        ;;
esac

_adm_u="$(ler_var_env ".env.api" "ADMIN_USER")"
_opr_u="$(ler_var_env ".env.api" "OPERADOR_USER")"
_prv_u="$(ler_var_env ".env.api" "PROVISIONADOR_USER")"
for _login in "$_adm_u" "$_opr_u" "$_prv_u"; do
    _login_trim="${_login#"${_login%%[!$WS]*}"}"
    case "$_login_trim" in
        *:*|*/*)
            echo "Erro: logins iniciais em .env.api não podem conter ':' ou '/'." >&2
            exit 1
            ;;
        controlador_*)
            echo "Erro: logins iniciais em .env.api não podem iniciar com 'controlador_'." >&2
            exit 1
            ;;
    esac
done
if [ "$_adm_u" = "$_opr_u" ] || [ "$_adm_u" = "$_prv_u" ] || [ "$_opr_u" = "$_prv_u" ]; then
    echo "Erro: ADMIN_USER, OPERADOR_USER e PROVISIONADOR_USER devem ser distintos." >&2
    exit 1
fi

_rc_port=0
_api_port="$(ler_var_env ".env.api" "API_PORT")" || _rc_port=$?
if [ "$_rc_port" -eq 2 ]; then
    exit 1
fi
if [ "$_rc_port" -eq 0 ]; then
    _api_port="${_api_port#"${_api_port%%[!$WS]*}"}"
    _api_port="${_api_port%"${_api_port##*[!$WS]}"}"
    if [ -n "$_api_port" ]; then
        _porta_norm="$_api_port"
        while :; do
            case "$_porta_norm" in
                0[0-9]*) _porta_norm="${_porta_norm#0}" ;;
                *) break ;;
            esac
        done
        case "$_porta_norm" in
            ""|*[!0-9]*)
                echo "Erro: API_PORT em .env.api deve ser um número inteiro entre 1 e 65535." >&2
                exit 1
                ;;
        esac
        if [ "${#_porta_norm}" -gt 5 ] || [ "$_porta_norm" -lt 1 ] || [ "$_porta_norm" -gt 65535 ]; then
            echo "Erro: API_PORT em .env.api deve ser um número inteiro entre 1 e 65535." >&2
            exit 1
        fi
        export API_PORT="$_porta_norm"
    fi
fi

if ! docker compose version >/dev/null 2>&1; then
    echo "Erro: plugin 'docker compose' não encontrado." >&2
    exit 1
fi

exec docker compose up --build "$@"
