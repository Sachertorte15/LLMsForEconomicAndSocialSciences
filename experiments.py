import json
import os
import re
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score

# --- Konfiguration ---
# 3 Modelle x 2 Varianten (Normal & Quantisiert) = 6 Modelle
MODELS_CONFIG = [
    # 1. Mistral Nemo
    {"name": "mistralai/mistral-nemo-instruct-2407", "quantized": False},
    {"name": "mistralai/mistral-nemo-instruct-2407", "quantized": True},
    # 2. Qwen 2.5 (7B)
    {"name": "Qwen/Qwen2.5-7B-Instruct", "quantized": False},
    {"name": "Qwen/Qwen2.5-7B-Instruct", "quantized": True},
    # 3. Gemma 2 (9B)
    {"name": "google/gemma-2-9b-it", "quantized": False},
    {"name": "google/gemma-2-9b-it", "quantized": True},
]

TEMPERATURE = 0.0
DATA_PATH = "data/items.jsonl"
RESULTS_DIR = "results"
os.makedirs(RESULTS_DIR, exist_ok=True)

LANGUAGES = ["en", "de", "fr"]

EXPERIMENT_COMBINATIONS = [
    {"prompt_lang": "en", "dataset_lang": "en"},
    {"prompt_lang": "en", "dataset_lang": "de"},
    {"prompt_lang": "en", "dataset_lang": "fr"},
    {"prompt_lang": "de", "dataset_lang": "de"},
    {"prompt_lang": "fr", "dataset_lang": "fr"},
]

# --- Prompt Templates ---
PROMPTS = {
    "zero_shot": {
        "en": "You are an expert linguist. Your task is to perform paraphrase detection. Determine if the following two sentences have the exact same meaning.\n\nSentence 1: \"{sentence_1}\"\nSentence 2: \"{sentence_2}\"\n\nRespond with EXACTLY ONE WORD: \"Yes\" if they are paraphrases of each other, or \"No\" if they are not.",
        "fr": "Vous êtes un linguiste expert. Votre tâche consiste à effectuer une détection de paraphrases. Déterminez si les deux phrases suivantes ont exactement le même sens.\n\nPhrase 1 : \"{sentence_1}\"\nPhrase 2 : \"{sentence_2}\"\n\nRépondez uniquement par \"Yes\" si les deux phrases sont des paraphrases l'une de l'autre, ou par \"No\" dans le cas contraire.\nRéponse :",
        "de": "Du bist ein Experte für Linguistik. Deine Aufgabe ist die Durchführung von Paraphrasenerkennung. Bestimme ob die beiden folgenden Sätze die exakt gleiche Bedeutung haben.\n\nSatz 1: \"{sentence_1}\"\nSatz 2: \"{sentence_2}\"\n\nAntworte nur mit \"Yes\", wenn sie Paraphrasen voneinander sind, oder mit \"No\", wenn nicht.\nAntwort:"
    },
    "few_shot": {
        "en": "You are an expert linguist. Your task is to perform paraphrase detection. Determine if the following two sentences have the exact same meaning. Respond with EXACTLY ONE WORD: \"Yes\" or \"No\".\n\nExample 1:\nSentence 1: \"{ex1_s1}\"\nSentence 2: \"{ex1_s2}\"\nAnswer: {ex1_label}\n\nExample 2:\nSentence 1: \"{ex2_s1}\"\nSentence 2: \"{ex2_s2}\"\nAnswer: {ex2_label}\n\nExample 3:\nSentence 1: \"{ex3_s1}\"\nSentence 2: \"{ex3_s2}\"\nAnswer: {ex3_label}\n\nExample 4:\nSentence 1: \"{ex4_s1}\"\nSentence 2: \"{ex4_s2}\"\nAnswer: {ex4_label}\n\nTarget:\nSentence 1: \"{sentence_1}\"\nSentence 2: \"{sentence_2}\"\nAnswer:",
        "fr": "Vous êtes un linguiste expert. Votre tâche consiste à effectuer une détection de paraphrases. Déterminez si les deux phrases suivantes ont exactement le même sens. Répondez uniquement par \"Yes\" ou \"No\".\n\nExemple 1 :\nPhrase 1 : \"{ex1_s1}\"\nPhrase 2 : \"{ex1_s2}\"\nRéponse : {ex1_label}\n\nExemple 2 :\nPhrase 1 : \"{ex2_s1}\"\nPhrase 2 : \"{ex2_s2}\"\nRéponse : {ex2_label}\n\nExemple 3 :\nPhrase 1 : \"{ex3_s1}\"\nPhrase 2 : \"{ex3_s2}\"\nRéponse : {ex3_label}\n\nExemple 4 :\nPhrase 1 : \"{ex4_s1}\"\nPhrase 2 : \"{ex4_s2}\"\nRéponse : {ex4_label}\n\nCible :\nPhrase 1 : \"{sentence_1}\"\nPhrase 2 : \"{sentence_2}\"\nRéponse :",
        "de": "Du bist ein Experte für Linguistik. Deine Aufgabe ist die Durchführung von Paraphrasenerkennung. Bestimme ob die beiden folgenden Sätze die exakt gleiche Bedeutung haben. Antworte nur mit \"Yes\" oder \"No\".\n\nBeispiel 1:\nSatz 1: \"{ex1_s1}\"\nSatz 2: \"{ex1_s2}\"\nAntwort: {ex1_label}\n\nBeispiel 2:\nSatz 1: \"{ex2_s1}\"\nSatz 2: \"{ex2_s2}\"\nAntwort: {ex2_label}\n\nBeispiel 3:\nSatz 1: \"{ex3_s1}\"\nSatz 2: \"{ex3_s2}\"\nAntwort: {ex3_label}\n\nBeispiel 4:\nSatz 1: \"{ex4_s1}\"\nSatz 2: \"{ex4_s2}\"\nAntwort: {ex4_label}\n\nZiel:\nSatz 1: \"{sentence_1}\"\nSatz 2: \"{sentence_2}\"\nAntwort:"
    },
    "cot": {
        "en": "You are an expert linguist. Your task is to perform paraphrase detection. Determine if the following two sentences have the exact same meaning. \n\nSentence 1: \"{sentence_1}\"\nSentence 2: \"{sentence_2}\"\n\nFirst, think step-by-step and write your reasoning inside <scratchpad> tags. Finally, on a new separate line, output ONLY \"Yes\" or \"No\".",
        "fr": "Vous êtes un linguiste expert. Votre tâche consiste à effectuer une détection de paraphrases. Déterminez si les deux phrases suivantes ont exactement le même sens.\n\nPhrase 1 : \"{sentence_1}\"\nPhrase 2 : \"{sentence_2}\"\n\nD'abord, réfléchissez étape par étape et écrivez votre raisonnement à l'intérieur des balises <scratchpad>. Enfin, sur une nouvelle ligne séparée, ne sortez que \"Yes\" ou \"No\".",
        "de": "Du bist ein Experte für Linguistik. Deine Aufgabe ist die Durchführung von Paraphrasenerkennung. Bestimme ob die beiden folgenden Sätze die exakt gleiche Bedeutung haben.\n\nSatz 1: \"{sentence_1}\"\nSatz 2: \"{sentence_2}\"\n\nDenke zuerst in Teilschritten und schreibe deine Argumentation in <scratchpad> tags. Gebe zuletzt, in einer seperaten Zeile, NUR \"Yes\" oder \"No\" aus."
    }
}

def load_items(filepath):
    items = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                items.append(json.loads(line))
    return items

def load_model_and_tokenizer(model_name, quantized):
    print(f"\n-> Lade Modell: {model_name} | Quantisiert: {quantized}")
    tokenizer = AutoTokenizer.from_pretrained(model_name)
    
    if quantized:
        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True
        )
        model = AutoModelForCausalLM.from_pretrained(
            model_name,
            quantization_config=bnb_config,
            device_map="auto"
        )
    else:
        model = AutoModelForCausalLM.from_pretrained(
            model_name,
            torch_dtype=torch.bfloat16,
            device_map="auto"
        )
    model.eval()
    return model, tokenizer

def get_llm_response(model, tokenizer, prompt, strategy):
    try:
        max_t = 400 if strategy == "cot" else 15
        
        messages = [{"role": "user", "content": prompt}]
        if hasattr(tokenizer, "apply_chat_template") and tokenizer.chat_template:
            input_text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        else:
            input_text = prompt

        inputs = tokenizer(input_text, return_tensors="pt").to(model.device)
        
        with torch.no_grad():
            outputs = model.generate(
                **inputs,
                max_new_tokens=max_t,
                temperature=TEMPERATURE if TEMPERATURE > 0 else None,
                do_sample=False if TEMPERATURE == 0 else True,
                pad_token_id=tokenizer.eos_token_id
            )
            
        generated_tokens = outputs[0][inputs.input_ids.shape[1]:]
        response = tokenizer.decode(generated_tokens, skip_special_tokens=True).strip()
        
        if strategy == "cot":
            match = re.search(r'(?:Label|Answer):\s*(Yes|No)', response, re.IGNORECASE)
            if match:
                return match.group(1).capitalize(), response
            matches = re.findall(r'\b(Yes|No)\b', response, re.IGNORECASE)
            if matches:
                return matches[-1].capitalize(), response
        else:
            match = re.search(r'\b(Yes|No)\b', response, re.IGNORECASE)
            if match:
                return match.group(1).capitalize(), response
                
        return "Unknown", response
    except Exception as e:
        print(f"Inferenz-Fehler: {e}")
        return "Unknown", str(e)

def run_experiments():
    all_items = load_items(DATA_PATH)
    print(f"Insgesamt {len(all_items)} Items aus {DATA_PATH} geladen.")
    
    for model_cfg in MODELS_CONFIG:
        model_name = model_cfg["name"]
        quantized = model_cfg["quantized"]
        model_tag = model_name.split("/")[-1] + ("_quantized" if quantized else "_normal")
        
        print(f"\n=======================================================")
        print(f"Starte Experimente für Modell: {model_name} (Quantized: {quantized})")
        print(f"=======================================================")
        
        model, tokenizer = load_model_and_tokenizer(model_name, quantized)
        model_all_metrics = []
        
        for combo in EXPERIMENT_COMBINATIONS:
            prompt_lang = combo["prompt_lang"]
            dataset_lang = combo["dataset_lang"]
            
            print(f"\n--- Kombination: Prompt [{prompt_lang.upper()}] | Test-Set [{dataset_lang.upper()}] ---")
            
            # Few-Shot Beispiele aus den ersten 4 Items generieren
            fs_examples = []
            for item in all_items[:4]:
                fs_examples.append({
                    "sentence_1": item[prompt_lang],
                    "sentence_2": item[f"{prompt_lang}_para"],
                    "label": "Yes"
                })
            
            combo_metrics = []
            combo_predictions = []
            
            for strategy in ["zero_shot", "few_shot", "cot"]:
                print(f"  -> Strategie: {strategy}")
                y_true = []
                y_pred = []
                
                for item in all_items:
                    # Paare generieren: 
                    # 1. Original vs Paraphrase -> Label "Yes" (Paraphrase)
                    # 2. Swapped vs Paraphrase -> Label "No" (Keine Paraphrase)
                    pairs = [
                        (item[dataset_lang], item[f"{dataset_lang}_para"], "Yes"),
                        (item[f"{dataset_lang}_swapped"], item[f"{dataset_lang}_para"], "No")
                    ]
                    
                    for s1, s2, true_label in pairs:
                        if strategy == "few_shot" and len(fs_examples) >= 4:
                            prompt = PROMPTS[strategy][prompt_lang].format(
                                ex1_s1=fs_examples[0]["sentence_1"], ex1_s2=fs_examples[0]["sentence_2"], ex1_label=fs_examples[0]["label"],
                                ex2_s1=fs_examples[1]["sentence_1"], ex2_s2=fs_examples[1]["sentence_2"], ex2_label=fs_examples[1]["label"],
                                ex3_s1=fs_examples[2]["sentence_1"], ex3_s2=fs_examples[2]["sentence_2"], ex3_label=fs_examples[2]["label"],
                                ex4_s1=fs_examples[3]["sentence_1"], ex4_s2=fs_examples[3]["sentence_2"], ex4_label=fs_examples[3]["label"],
                                sentence_1=s1, sentence_2=s2
                            )
                        else:
                            prompt = PROMPTS[strategy][prompt_lang].format(sentence_1=s1, sentence_2=s2)
                            
                        pred_label, raw_text = get_llm_response(model, tokenizer, prompt, strategy)
                        
                        if pred_label in ["Yes", "No"]:
                            y_true.append(1 if true_label == "Yes" else 0)
                            y_pred.append(1 if pred_label == "Yes" else 0)
                        else:
                            print(f"      Warnung: Konnte Label nicht extrahieren (ID: {item.get('id', 'Unknown')})")
                        
                        combo_predictions.append({
                            "id": item.get("id"),
                            "model": model_tag,
                            "dataset_lang": dataset_lang,
                            "prompt_lang": prompt_lang,
                            "strategy": strategy,
                            "true_label": true_label,
                            "pred_label": pred_label,
                            "raw_response": raw_text
                        })
                
                if len(y_true) > 0:
                    acc = accuracy_score(y_true, y_pred)
                    prec = precision_score(y_true, y_pred, zero_division=0)
                    rec = recall_score(y_true, y_pred, zero_division=0)
                    f1 = f1_score(y_true, y_pred, zero_division=0)
                    
                    metric_entry = {
                        "Model": model_tag,
                        "Prompt_Lang": prompt_lang,
                        "Dataset_Lang": dataset_lang,
                        "Strategy": strategy,
                        "Accuracy": round(acc, 4),
                        "Precision": round(prec, 4),
                        "Recall": round(rec, 4),
                        "F1_Score": round(f1, 4)
                    }
                    combo_metrics.append(metric_entry)
                    model_all_metrics.append(metric_entry)
            
            # Speichern pro Kombination & Modell im Ordner results/
            metrics_filename = os.path.join(RESULTS_DIR, f"metrics_{model_tag}_prompt_{prompt_lang}_test_{dataset_lang}.json")
            preds_filename = os.path.join(RESULTS_DIR, f"predictions_{model_tag}_prompt_{prompt_lang}_test_{dataset_lang}.json")
            
            with open(metrics_filename, "w", encoding="utf-8") as f:
                json.dump(combo_metrics, f, indent=4, ensure_ascii=False)
                
            with open(preds_filename, "w", encoding="utf-8") as f:
                json.dump(combo_predictions, f, indent=4, ensure_ascii=False)
                
        # Speicherbedarf der GPU freigeben vor dem nächsten Modell
        del model
        del tokenizer
        torch.cuda.empty_cache()

    print("\nAlle Experimente für alle 6 Modelle erfolgreich abgeschlossen!")

if __name__ == '__main__':
    run_experiments()