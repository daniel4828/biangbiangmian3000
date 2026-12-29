// Übersetzen auf dem Mac selbst mit den geladenen Sprachen von macOS (#1991): ohne Netz und ohne Wartezeit.
import Foundation
import NaturalLanguage
import Translation

@MainActor
enum LocalTranslate {
    static let enabledKey = "translateLocally"
    static var enabled: Bool { UserDefaults.standard.object(forKey: enabledKey) as? Bool ?? true }

    /// Fertige Sitzungen je Sprachpaar; die erste Übersetzung eines Paars lädt das Modell.
    private static var sessions: [String: Any] = [:]

    /// Sprache des Textes, nil wenn unsicher.
    static func detect(_ text: String) -> String? {
        let han = text.range(of: #"\p{Han}"#, options: .regularExpression) != nil
        let kana = text.range(of: #"[\p{Hiragana}\p{Katakana}]"#, options: .regularExpression) != nil
        if han && !kana { return "zh-CN" }
        return best(text, among: [.japanese] + TranslateSettings.languages.filter { $0.code != "zh" }
            .map { NLLanguage($0.code) })
    }

    /// Sprache unter den genannten, nil wenn unsicher.
    static func detect(_ text: String, among codes: [String]) -> String? {
        best(text, among: codes.map { NLLanguage($0) })
    }

    private static func best(_ text: String, among languages: [NLLanguage]) -> String? {
        let recognizer = NLLanguageRecognizer()
        recognizer.languageConstraints = languages
        recognizer.processString(text)
        guard let (language, confidence) = recognizer.languageHypotheses(withMaximum: 1).first, confidence > 0.5 else {
            return nil
        }
        return language.rawValue
    }

    /// nil: Sprachen nicht geladen, macOS zu alt oder abgeschaltet.
    static func translate(_ text: String, source: String, target: String) async throws -> String? {
        guard enabled, #available(macOS 26.0, *) else { return nil }
        let from = language(source), to = language(target)
        guard await LanguageAvailability().status(from: from, to: to) == .installed else { return nil }
        let key = "\(source)>\(target)"
        let session = sessions[key] as? TranslationSession ?? TranslationSession(installedSource: from, target: to)
        sessions[key] = session
        do {
            let result = try await session.translate(text).targetText
            return result.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : result
        } catch {
            sessions[key] = nil
            throw error
        }
    }

    /// true, wenn für die eingestellten Sprachen oder eine Lernsprache noch ein Paket fehlt.
    static func missingLanguages() async -> Bool {
        guard enabled, #available(macOS 26.0, *) else { return false }
        let target = TranslateSettings.target
        for source in Set([TranslateSettings.second, "zh", "es", "fr", "en"]) where source != target {
            if await LanguageAvailability().status(from: language(source), to: language(target)) == .supported { return true }
        }
        return false
    }

    /// Lädt die Modelle des Hauptpaars, damit auch die erste Übersetzung sofort kommt.
    static func prewarm() {
        Task {
            _ = try? await translate("你好", source: "zh", target: TranslateSettings.target == "zh" ? "de" : TranslateSettings.target)
            _ = try? await translate("Hallo", source: "de", target: TranslateSettings.target == "de" ? "zh" : TranslateSettings.target)
        }
    }

    private static func language(_ code: String) -> Locale.Language {
        Locale.Language(identifier: code.hasPrefix("zh") ? "zh-Hans" : code)
    }
}
