/**
 * The texts of the scanner in German and English, in the language that the user has
 * chosen in InvenTree. Placeholders are written as {name}.
 */

const TEXTS = {
    en: {
        // Scanner
        reading: 'Reading the code …',
        opening: 'Opening …',
        unknown_code: 'InvenTree does not know this code.',
        old_code: 'This QR code is no longer valid. Scan one that is on the screen now.',

        // A bag that is booked already
        bag_booked: 'This bag is already booked.',
        bag_another: 'Book another bag with the same code',

        // Header
        close: 'Close',
        mpn: 'Part number (MPN)',
        manufacturer: 'Manufacturer',
        quantity: 'Quantity',
        batch: 'Batch',
        sku: 'Supplier number',
        order: 'Order',
        in_stock: 'In stock',
        category: 'Category',
        missing: 'not on the label',
        instruction: 'Scan a QR code or click it.',
        instruction_type: 'Type it and press Enter.',
        instruction_search: 'Type a name, then scan a QR code or click it.',
        instruction_location: 'Scan the code on the shelf, or type a name and choose.',

        // Known part
        choose_action: 'What do you want to do with this bag?',
        receive: 'Receive on {order}',
        receive_open: '{open} of {ordered} pieces open',
        receive_part: 'Receive {quantity} on {order}',
        receive_part_hint: '{rest} pieces stay open',
        receive_all: 'Receive all {quantity} on {order}',
        receive_all_hint: 'Only {open} pieces are open',
        receive_split: 'Receive {open} on {order}, {rest} as free stock',
        receive_split_hint: 'Books two stock items',
        new: 'Book as new stock',
        order_stays_open: 'The order stays open',
        add: 'Add to existing stock',
        add_hint: '{quantity} pieces in {location}',
        pieces: '{quantity} pieces',
        add_batch: 'batch {batch}',
        add_choose: 'Choose from {count} stock items',
        no_location: 'no location',
        open_part: 'Only open the part',
        books_nothing: 'Books nothing',
        not_placed: 'The order {order} is not placed yet. Place it in InvenTree to receive parts on it.',
        delivered: 'The order {order} has already delivered this part. Check that this bag is not booked yet.',
        no_right: 'You do not have the rights to book this part.',
        choose_order: 'Which order is this bag from?',
        other_order: 'Another order',
        more: '{count} more',
        show_more: 'Show more',
        show_first: 'Back to the first',
        choose_over: 'The bag has more pieces than are open. How do you want to book them?',
        choose_stock: 'Which stock item do you want to add the bag to?',
        choose_part: 'Several parts have this number. Which one is it?',

        // Unknown part
        searching: 'Searching the distributors …',
        choose_create: 'This part is not in InvenTree yet. Create it?',
        create_book: 'Create and book',
        create_only: 'Only create',
        create_only_hint: 'Without stock',
        choose_similar: 'No exact match. Is it one of these parts?',
        other_manufacturer: 'InvenTree has {mpn} from {manufacturer}. Is this a different part?',
        create_separate: 'Yes, create a separate part',
        use_existing: 'No, use the existing part',
        choose_category: 'No category fits for sure. Where does the part belong?',
        find_category: 'Which category does the part belong to?',
        other_category: 'Search another category',
        default_category: 'Your default category',
        not_found: 'No distributor found "{mpn}". Correct the part number.',
        not_searched: 'The search for "{mpn}" is not complete. Search again?',
        enter_mpn: 'The label has no part number. Enter it.',
        type_mpn: 'Enter another part number',
        search: 'Search',
        search_again: 'Search again',
        source_failed: 'The search at {source} failed ({reason}).',
        source_others: 'What you see is from the other distributors, so you can go on.',
        cannot_create: 'This part is not in InvenTree, and you do not have the rights to create it.',
        exists: 'The part was created in the meantime.',

        // Settings
        location: 'Location',
        location_order: 'as in the order',
        location_missing: 'not chosen',
        print: 'Print label',
        yes: 'Yes',
        no: 'No',
        cancel: 'Cancel',
        back: 'Back',
        ok: 'Apply',
        enter_quantity: 'How many pieces are in the bag?',
        enter_location: 'Where do you put the bag?',
        search_location: 'Name of the location',
        search_category: 'Name of the category',
        nothing_found: 'Nothing found.',

        // Result
        booking: 'Booking …',
        creating: 'Creating the part …',
        booked: '{quantity} × {part} booked.',
        booked_in: '{quantity} × {part} booked in {location}.',
        created: '{part} created.',
        printed: 'Label printed.',
        print_failed: 'The stock is booked, but the label was not printed.',
        print_again: 'Print again',
        done: 'Close without a label',
        open_label: 'Open the label',
        finish_first: 'Finish or cancel this bag first. The new code was not used.',
        structural: '"{location}" cannot hold stock. Choose a location below it.',
        location_set: 'Location: {location}',

        // Errors from the server, by their code
        error_not_placed: 'The order is not placed yet, so nothing was booked.',
        error_line_complete: 'The order is already complete, so nothing was booked.',
        error_quantity: 'Enter a quantity of more than 0.',
        error_location: 'This location cannot be used. Choose another one.',
        error_not_added: 'Nothing can be added to this stock item.',
        error_no_template: 'InvenTree has no label template for stock items.',
        error_already_booked: 'This bag is already booked. Nothing was booked again.',
        error_offline: 'InvenTree does not answer. Wait a moment and try again.',
        error_401: 'You are logged out. Log in again and repeat the scan.',
        error_403: 'You do not have the rights for this.',
        error: 'That did not work: {reason}',
    },
    de: {
        reading: 'Code wird gelesen …',
        opening: 'Wird geöffnet …',
        unknown_code: 'InvenTree kennt diesen Code nicht.',
        old_code: 'Dieser QR-Code gilt nicht mehr. Scanne einen, der jetzt auf dem Bildschirm ist.',

        bag_booked: 'Dieser Beutel ist schon eingebucht.',
        bag_another: 'Weiteren Beutel mit gleichem Code einbuchen',

        close: 'Schließen',
        mpn: 'Teilenummer (MPN)',
        manufacturer: 'Hersteller',
        quantity: 'Menge',
        batch: 'Losnummer',
        sku: 'Artikelnummer',
        order: 'Bestellung',
        in_stock: 'Im Lager',
        category: 'Kategorie',
        missing: 'nicht auf dem Label',
        instruction: 'QR-Code scannen oder anklicken.',
        instruction_type: 'Eintippen und Enter drücken.',
        instruction_search: 'Namen eintippen, dann QR-Code scannen oder anklicken.',
        instruction_location: 'Code am Lagerort scannen, oder Namen eintippen und auswählen.',

        choose_action: 'Was soll mit diesem Beutel passieren?',
        receive: 'Wareneingang auf {order}',
        receive_open: '{open} von {ordered} Stück offen',
        receive_part: '{quantity} Stück auf {order} buchen',
        receive_part_hint: '{rest} Stück bleiben offen',
        receive_all: 'Alle {quantity} Stück auf {order} buchen',
        receive_all_hint: 'Offen sind nur {open} Stück',
        receive_split: '{open} Stück auf {order}, {rest} als freien Bestand',
        receive_split_hint: 'Bucht zwei Bestände',
        new: 'Als neuen Bestand einbuchen',
        order_stays_open: 'Die Bestellung bleibt offen',
        add: 'Zu vorhandenem Bestand addieren',
        add_hint: '{quantity} Stück in {location}',
        pieces: '{quantity} Stück',
        add_batch: 'Losnummer {batch}',
        add_choose: 'Aus {count} Beständen wählen',
        no_location: 'ohne Lagerort',
        open_part: 'Nur Teil öffnen',
        books_nothing: 'Bucht nichts',
        not_placed: 'Die Bestellung {order} ist noch nicht aufgegeben. Gib sie in InvenTree auf, um Wareneingang zu buchen.',
        delivered: 'Die Bestellung {order} hat dieses Teil schon geliefert. Prüfe, ob dieser Beutel schon gebucht ist.',
        no_right: 'Dir fehlen die Rechte, um dieses Teil einzubuchen.',
        choose_order: 'Aus welcher Bestellung ist dieser Beutel?',
        other_order: 'Andere Bestellung',
        more: '{count} weitere',
        show_more: 'Weitere anzeigen',
        show_first: 'Zurück zum Anfang',
        choose_over: 'Im Beutel sind mehr Stück als offen. Wie soll gebucht werden?',
        choose_stock: 'Zu welchem Bestand soll der Beutel addiert werden?',
        choose_part: 'Mehrere Teile haben diese Nummer. Welches ist es?',

        searching: 'Suche bei den Distributoren …',
        choose_create: 'Dieses Teil gibt es in InvenTree noch nicht. Anlegen?',
        create_book: 'Anlegen und einbuchen',
        create_only: 'Nur anlegen',
        create_only_hint: 'Ohne Bestand',
        choose_similar: 'Kein exakter Treffer. Ist es eines dieser Teile?',
        other_manufacturer: 'InvenTree hat {mpn} von {manufacturer}. Ist das hier ein anderes Teil?',
        create_separate: 'Ja, als eigenes Teil anlegen',
        use_existing: 'Nein, das vorhandene Teil verwenden',
        choose_category: 'Keine Kategorie passt sicher. Wohin gehört das Teil?',
        find_category: 'In welche Kategorie gehört das Teil?',
        other_category: 'Andere Kategorie suchen',
        default_category: 'Deine Standardkategorie',
        not_found: 'Kein Distributor kennt „{mpn}“. Korrigiere die Teilenummer.',
        not_searched: 'Die Suche nach „{mpn}“ war nicht vollständig. Noch einmal suchen?',
        enter_mpn: 'Auf dem Label steht keine Teilenummer. Gib sie ein.',
        type_mpn: 'Andere Teilenummer eingeben',
        search: 'Suchen',
        search_again: 'Erneut suchen',
        source_failed: 'Die Suche bei {source} ist fehlgeschlagen ({reason}).',
        source_others: 'Die Angaben kommen von den anderen Distributoren, du kannst also weitermachen.',
        cannot_create: 'Dieses Teil gibt es in InvenTree nicht, und dir fehlen die Rechte, um es anzulegen.',
        exists: 'Das Teil wurde inzwischen angelegt.',

        location: 'Lagerort',
        location_order: 'laut Bestellung',
        location_missing: 'nicht gewählt',
        print: 'Label drucken',
        yes: 'Ja',
        no: 'Nein',
        cancel: 'Abbrechen',
        back: 'Zurück',
        ok: 'Übernehmen',
        enter_quantity: 'Wie viele Stück sind im Beutel?',
        enter_location: 'Wohin kommt der Beutel?',
        search_location: 'Name des Lagerorts',
        search_category: 'Name der Kategorie',
        nothing_found: 'Nichts gefunden.',

        booking: 'Wird gebucht …',
        creating: 'Teil wird angelegt …',
        booked: '{quantity} × {part} eingebucht.',
        booked_in: '{quantity} × {part} eingebucht in {location}.',
        created: '{part} angelegt.',
        printed: 'Label gedruckt.',
        print_failed: 'Der Bestand ist gebucht, aber das Label wurde nicht gedruckt.',
        print_again: 'Erneut drucken',
        done: 'Ohne Label schließen',
        open_label: 'Label öffnen',
        finish_first: 'Schließe diesen Beutel zuerst ab oder brich ab. Der neue Code wurde nicht verwendet.',
        structural: 'In „{location}“ kann nichts liegen. Wähle einen Lagerort darunter.',
        location_set: 'Lagerort: {location}',

        error_not_placed: 'Die Bestellung ist noch nicht aufgegeben, deshalb wurde nichts gebucht.',
        error_line_complete: 'Die Bestellung ist schon vollständig, deshalb wurde nichts gebucht.',
        error_quantity: 'Gib eine Menge größer als 0 ein.',
        error_location: 'Dieser Lagerort geht nicht. Wähle einen anderen.',
        error_not_added: 'Zu diesem Bestand kann nichts addiert werden.',
        error_no_template: 'InvenTree hat keine Label-Vorlage für Bestände.',
        error_already_booked: 'Dieser Beutel ist schon eingebucht. Es wurde nichts doppelt gebucht.',
        error_offline: 'InvenTree antwortet nicht. Warte kurz und versuche es noch einmal.',
        error_401: 'Du bist abgemeldet. Melde dich neu an und scanne noch einmal.',
        error_403: 'Dir fehlen die Rechte dafür.',
        error: 'Das hat nicht geklappt: {reason}',
    },
};

/** The language in InvenTree: the choice of the user, else the default of the server. */
export function language() {
    const chosen =
        stored(globalThis.localStorage, 'session-settings')?.language ||
        stored(globalThis.sessionStorage, 'server-api-state')?.server?.default_locale ||
        'en';
    return String(chosen).toLowerCase().startsWith('de') ? 'de' : 'en';
}

export function text(key, values = {}) {
    return TEXTS[language()][key].replace(/\{(\w+)\}/g, (_all, name) => values[name]);
}

export function has(key) {
    return key in TEXTS.en;
}

export function number(value) {
    return new Intl.NumberFormat(language(), { maximumFractionDigits: 5 }).format(value);
}

function stored(storage, key) {
    try {
        return JSON.parse(storage.getItem(key)).state;
    } catch {
        return undefined;
    }
}

export { TEXTS };
