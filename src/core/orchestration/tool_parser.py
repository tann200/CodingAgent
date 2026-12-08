from typing import Dict, Any, Optional
import json
import logging
import re
import yaml

logger = logging.getLogger(__name__)


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Extract and parse a JSON object with 'name'/'tool' and 'arguments' keys.

    E-02: The previous implementation used a regex that assumed 'name' is the
    first key and excluded nested braces before it ([^}]*).  This broke for any
    key order and any nested object before 'name'.

    Replacement: walk the string character-by-character to find every
    brace-balanced candidate, then try json.loads on each.  Accepts the first
    candidate that contains the required keys regardless of order.
    """
    if not text:
        return None

    i = 0
    length = len(text)
    while i < length:
        if text[i] != "{":
            i += 1
            continue
        # Found an opening brace — walk forward tracking brace depth.
        depth = 0
        start = i
        in_string = False
        escape_next = False
        j = i
        while j < length:
            ch = text[j]
            if escape_next:
                escape_next = False
            elif ch == "\\":
                escape_next = True
            elif ch == '"' and not escape_next:
                in_string = not in_string
            elif not in_string:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidate = text[start : j + 1]
                        parsed = None
                        try:
                            parsed = json.loads(candidate, strict=False)
                        except Exception:
                            try:
                                cleaned = re.sub(r",\s*([\]}])", r"\1", candidate)
                                parsed = json.loads(cleaned, strict=False)
                            except Exception:
                                try:
                                    parsed = yaml.safe_load(candidate)
                                except Exception:
                                    parsed = None
                        if isinstance(parsed, dict):
                            raw_name = parsed.get("name") or parsed.get("tool")
                            raw_args = parsed.get("arguments")
                            if raw_args is None:
                                raw_args = parsed.get("parameters")
                            if raw_name and raw_args is not None:
                                if isinstance(raw_args, str):
                                    try:
                                        raw_args = json.loads(raw_args)
                                    except Exception:
                                        pass
                                return {
                                    "name": raw_name,
                                    "arguments": raw_args,
                                }
                        break
            j += 1
        i += 1
    return None


def parse_tool_block(text: str) -> Optional[Dict[str, Any]]:
    """
    Parses JSON tool blocks from markdown text.

    Primary format:
    ```json
    {"name": "tool_name", "arguments": {"arg_name": "value"}}
    ```
    """
    if not text:
        return None

    # Strip channel thought tags and <think>...</think> (including unclosed <think>)
    # before parsing so draft or rejected tool calls inside chain-of-thought never execute.
    cleaned_text = re.sub(
        r"<\|channel\|>thought.*?<\|/channel\|>", "", text, flags=re.DOTALL
    )
    cleaned_text = re.sub(
        r"<think>.*?(?:</think>|$)", "", cleaned_text, flags=re.DOTALL | re.IGNORECASE
    ).strip()
    if not cleaned_text:
        return None

    # E-01: Prepare a fence-stripped version for last-resort inline parsing.
    # The original pattern was an empty string r"" which is a no-op in re.sub
    # (matches zero-width position between every character, inserts "").
    # We only apply this strip to the final fallback paths — fence-based patterns
    # still operate on cleaned_text (which retains the fences).
    fenceless_text = re.sub(r"```[a-z]*\n?|```", "", cleaned_text, flags=re.DOTALL).strip()

    _CLOSE_FENCE = r"```[ \t]*(?:\n|$)"

    json_patterns = [
        r"```json\s*\n(.*?)\n" + _CLOSE_FENCE,
        r"```\s*\n(\{.*?\})\n" + _CLOSE_FENCE,
    ]

    for pattern in json_patterns:
        match = re.search(pattern, cleaned_text, re.DOTALL | re.IGNORECASE)
        if match:
            json_content = match.group(1).strip()
            try:
                parsed = json.loads(json_content, strict=False)
                raw_name = parsed.get("name") or parsed.get("tool")
                raw_args = parsed.get("arguments")
                if raw_args is None:
                    raw_args = parsed.get("parameters")
                if raw_name and raw_args is not None:
                    if isinstance(raw_args, str):
                        try:
                            raw_args = json.loads(raw_args)
                        except Exception:
                            pass
                    logger.debug(
                        f"parse_tool_block: JSON parse succeeded for tool '{raw_name}'"
                    )
                    return {
                        "name": raw_name,
                        "arguments": raw_args,
                    }
            except Exception:
                pass

    yaml_patterns = [
        r"```yaml\s*\n(.*?)" + _CLOSE_FENCE,
    ]

    for pattern in yaml_patterns:
        match = re.search(pattern, cleaned_text, re.DOTALL | re.IGNORECASE)
        if match:
            yaml_content = match.group(1).strip()
            try:
                parsed = yaml.safe_load(yaml_content)
                if isinstance(parsed, dict):
                    if parsed.get("name") and parsed.get("arguments") is not None:
                        args = parsed["arguments"]
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except Exception:
                                pass
                        if isinstance(args, dict):
                            logger.debug(
                                f"parse_tool_block: YAML parse succeeded for tool '{parsed['name']}'"
                            )
                            return {"name": parsed["name"], "arguments": args}
                    # Compact format: tool name as the top-level key
                    for key in parsed:
                        if isinstance(parsed[key], dict) and "path" in parsed[key]:
                            logger.debug(
                                f"parse_tool_block: YAML compact format for tool '{key}'"
                            )
                            return {"name": key, "arguments": parsed[key]}
            except Exception:
                pass

    # Inline YAML: bare YAML not wrapped in code fences
    try:
        inline_parsed = yaml.safe_load(fenceless_text)
        if isinstance(inline_parsed, dict):
            if inline_parsed.get("name") and inline_parsed.get("arguments") is not None:
                args = inline_parsed["arguments"]
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        pass
                if isinstance(args, dict):
                    logger.debug(
                        f"parse_tool_block: inline YAML succeeded for tool '{inline_parsed['name']}'"
                    )
                    return {"name": inline_parsed["name"], "arguments": args}
    except Exception:
        pass

    inline_result = _extract_json_object(fenceless_text)
    if inline_result:
        logger.debug(
            f"parse_tool_block: inline JSON succeeded for tool '{inline_result.get('name')}'"
        )
        return inline_result

    xml_result = _parse_qwen3_xml(fenceless_text)
    if xml_result:
        logger.debug(
            f"parse_tool_block: Qwen3 XML succeeded for tool '{xml_result.get('name')}'"
        )
        return xml_result

    logger.debug(
        f"parse_tool_block: all parse methods failed. "
        f"Input length={len(text)}, cleaned length={len(cleaned_text)}"
    )

    return None


def _parse_qwen3_xml(text: str) -> Optional[Dict[str, Any]]:
    """Parse Qwen3, DeepSeek, and Gemma markup tool call formats.

    Supports:
    1. Standard Qwen3 XML format:
       <tool_call>
         <name>tool_name</name>
         <arguments>{"arg": "val"}</arguments>
       </tool_call>
    2. DeepSeek / Gemma tag format:
       <function=tool_name>{"arg": "val"}</function>
       or <function=tool_name><parameter=k>v</parameter></function>
    """
    # 1. DeepSeek / Gemma tag format: <function=name>...</function>
    func_tag_match = re.search(r"<function=([A-Za-z_]\w*)>(.*?)</function>", text, re.DOTALL)
    if func_tag_match:
        tool_name = func_tag_match.group(1)
        body = func_tag_match.group(2).strip()
        try:
            parsed_args = json.loads(body, strict=False)
            if isinstance(parsed_args, dict):
                return {"name": tool_name, "arguments": parsed_args}
        except Exception:
            pass

        # Try <parameter=name>value</parameter>
        param_matches = re.findall(r"<parameter=([A-Za-z_]\w*)>(.*?)</parameter>", body, re.DOTALL)
        if param_matches:
            parsed_args = {}
            for k, v in param_matches:
                v_clean = v.strip()
                try:
                    parsed_args[k] = json.loads(v_clean, strict=False)
                except Exception:
                    parsed_args[k] = v_clean
            return {"name": tool_name, "arguments": parsed_args}

        return {"name": tool_name, "arguments": {}}

    # 2. Qwen3 XML format: <name>...</name> and <arguments|parameters>...</arguments|parameters>
    name_pattern = r"<name>\s*([A-Za-z_]\w*)\s*</name>"
    args_pattern = r"<(?:arguments|parameters)>\s*(.*?)\s*</(?:arguments|parameters)>"

    name_match = re.search(name_pattern, text, re.DOTALL)
    args_match = re.search(args_pattern, text, re.DOTALL)

    if not name_match:
        return None

    tool_name = name_match.group(1)

    if args_match:
        args_str = args_match.group(1).strip()
        try:
            args = json.loads(args_str, strict=False)
            if isinstance(args, dict):
                return {"name": tool_name, "arguments": args}
        except Exception:
            pass

    return {"name": tool_name, "arguments": {}}


def parse_response_tool_call(
    content: Optional[str],
    reasoning_content: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Parse a tool call from assistant ``content``, rescuing from ``reasoning_content`` if empty.

    TASK-29: Local reasoning servers (llama-server, LM Studio, Ollama) can
    occasionally emit a JSON/XML tool call inside ``reasoning_content`` while
    returning an empty ``content`` string. Trying ``reasoning_content`` as a
    fallback rescues the turn instead of treating it as an empty response.
    """
    if content:
        parsed = parse_tool_block(content)
        if parsed:
            return parsed
    if reasoning_content and not (content or "").strip():
        rescued = parse_tool_block(reasoning_content)
        if rescued:
            logger.info(
                "tool_call_rescued_from_reasoning: rescued tool '%s' from reasoning_content",
                rescued.get("name"),
            )
            return rescued
    return None
